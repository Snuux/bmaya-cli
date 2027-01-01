# Skin weights

`bmaya skin` reads, writes and edits the weights of a skinned mesh in one call, with numbers to check the result and pictures through `bmaya views`. Agents used to do this with `skinPercent` loops, `copySkinWeights` wrappers and numpy.

`bmaya guide skin` has the order of work for a whole body, which joints hold each part of it, and when weights are not the cure.

## The report

`bmaya skin [NAMES]` reports each mesh. With no names it takes the selected skinned meshes, or every skinned mesh in the scene.

| Key | Means |
|---|---|
| `skin` | The skin cluster; `null` for a named mesh that has none. |
| `influences` | Each influence with `verts` (how many vertices it moves) and `max` (its biggest weight), most vertices first. `--limit` sets how many are listed (default 30); `with_weight` counts those that hold any, listed or not. |
| `most_per_vertex` | The most influences any one vertex has. |
| `max_influences`, `method`, `normalize` | The cluster's own settings. |
| `bind_pose` | `at: true` when every influence stands where it stood at bind time, else the joints that `moved`. |
| `unused` | Influences that carry no weight. |
| `issues`, `sample` | What a game engine trips on, with a few vertex numbers per kind. |
| `rows` | With `--verts 0:20,57`: the weights of those vertices. |
| `by_hand` | The vertices the artist painted since bmaya's last edit: `verts`, `where` (patches, each with a vertex and the joint that holds most), `lost_joints`. `null` when bmaya cannot tell. See [Hand work](#hand-work). |
| `shapes` | The corrective shapes of [`--shape`](#corrective-shapes): `made_for`, how far each is on now (`at`), `stale` when the weights under it are others now, `by_hand` when it was sculpted since. |
| `stray` | On a body, skin that follows a joint of another part, like a hip that goes with the hand: `joint` holds it, `near` is the joint it lies at, `verts`, `most` is the greatest share, `fix` the command that gives it back. Joints next to each other may share skin, and so may cloth with any joint above it. |
| `steps` | The edits that made this skin, as the options of `bmaya skin`. `--replay` does them again. |

The issues are:
- vertices with more influences than `--max` (default 4: Godot and Unity take 4 by default);
- weights that do not add up to 1 (off by more than 0.001);
- unweighted vertices;
- dual quaternion or blended skinning;
- influences that are not joints;
- several skin clusters on one mesh;
- skin of a body that follows a joint of another part of it (`stray`).

A skeleton away from its bind pose and influences with no weight are reported, not counted as issues, because both are normal in an animated scene.

`bmaya audit` adds the same issues to a skinned mesh's entry, with `skin: {name, influences, most_per_vertex}`. `bmaya export` and `export --game-exporter` list them in `issues` and still write the file.

## Weights files

`--save FILE` writes:

```json
{"mesh":"hand_r","skin":"hand_r_skin","verts":623,"joints":["hand_r","arm_r"],"max_influences":4,
 "weights":[{"hand_r":0.7,"arm_r":0.3},{"hand_r":1.0}]}
```

Weights are rounded to 6 digits, largest first.

`--load FILE` reads one of three forms:
- a list with one `{joint: weight}` object per vertex;
- an object whose `"weights"` holds that list (other keys are ignored, so a file that also carries bones or points loads as it is);
- `{"weights": {"12": {...}, "40": {...}}}`, which sets only the vertices it names.

The list must have one entry per vertex. For a mesh whose topology changed, copy instead (below).

`--rename` maps the joint names in the file to the scene's joints: `"{}_r"` puts each name into the pattern, `"rig:{}"` adds a namespace, `arm=forearm_r` maps one name. Entries combine: `"{}_r,arm=forearm_r"`. Keep the quotes: PowerShell reads `{}` as a script block.

The file is read by Maya itself, so a large mesh does not travel through the command's reply. 50,000 vertices with 60 joints make a 2.9 MB file and load in under a second.

## Before the bind

Some trouble no weights mend: finger joints that stand beside the fingers, an elbow with one edge loop. `--check` names it before the bind and changes nothing:

```bash
bmaya skin body --check hips
bmaya skin body --check hips -o joints.png
bmaya skin body --check hips --mend          # the joints go to their places
```

`issues` has one sentence for each kind of trouble, `worst` lists the places, the worst first (`--limit N`, 10 by default):

| `issue` | What it says | Fields |
|---|---|---|
| `outside` | the joint is outside the body | `to`: where to move it, `off`: how far that is, `like`: the joint of the other side it was measured by |
| `wrong finger` | the finger's joints stand inside the finger next to it | the same |
| `aside` | the joint is in the flesh, but far from the middle of the limb | the same |
| `loops` | fewer than three edge loops cross an elbow, a knee or a finger joint | `loops`, `bend` in degrees, `at`, `edges` to cut for one more loop; `loops_at` when three close loops lie elsewhere on the limb |
| `one place` | two joints stand in one place and share the flesh | `with`, `at` |
| `normals` | faces wound against their neighbours, closed parts inside out | `faces`, `shells` |
| `sides` | a joint is not where its twin on the other side is, or the limb is thicker | `twin`, `off` and `to`, or `radius` of both |

- What good skeletons do is no trouble: a knee or an elbow may stand toward the front or the back, a clavicle and a hip need no middle, tips may stand outside, a knuckle may stand toward the back of the hand. The limits were measured on finished bodies.
- A place is the middle of the limb by its cross-sections. When the other side stands well, it is the mirror image of its joint.
- Where the edges run in no loops (a scan, a triangulated mesh, quads laid without regard to the limb), no loop can be added. When too few rows of vertices cross such a bend, `notes` says so with the lowest number of rows, and it is no issue.
- Where a mesh ends, at a sleeve or a wrist without a hand, the joint is not judged. Bodies that are not recognised get their normals and sides checked; `--role arm_l=joint12` names a joint, `--skip weapon_r` leaves one out.
- `next` holds the command to go on with. On a mesh that already has a skin the check looks at the bind pose.
- `-o FILE` draws the worst places through the skin, up to three, a line of views for each from the sides that show the offset: a red dot where a joint stands, a green one where it goes. `pictured` names the joints.

`--mend` moves every joint that has a `to` there, in one undo step. What hangs below a joint stays where it is, and the joints keep their axes. The reply lists `moved` and says what the check finds afterwards. A joint that an IK handle, a constraint or a lock holds is left alone and listed in `skipped` with the reason. The command refuses, and says how to go on, when the joints already move a mesh or have keys.

`--bind` runs the same check and puts the worst of it into its `issues`.

## Binding a mesh

`bmaya skin MESH --bind [ROOT]` binds a mesh to a skeleton that is ready, in one undo step and without a window. Maya's own binds are of little use here: the closest-distance bind gives the hip to a hand that hangs beside it, and the heat map and geodesic voxel binds need a window.

ROOT is the top joint of the skeleton or a group that holds it. Without it the command takes the only skeleton of the scene. The joints are taken as they stand, so put the skeleton into its rest pose first. On a mesh that has a skin, all its weights but [hand work](#hand-work) are made anew at the bind pose, on the skin's own joints unless ROOT is given; the pose and the keys do not change.

Some rigs skin a helper that stands in the shoulder and follows the arm, not the arm itself. The helper then holds the flesh of the arm. When there are several, the command turns the arm for a moment and takes the one that turns with it; `stand_ins` in the reply names them.

How the weights are made:
1. The mesh is filled with small cubes, 400 along its longest side. Each cube looks out six ways and counts the skin it crosses, so an open sleeve or a missing face does not empty the body. Two neighbouring cubes are joined only when no skin runs between them: an arm 4 mm from the hip stays apart from it.
2. Each bone holds the core of the flesh around it. Its hold spreads through the joined cubes like heat, and each vertex takes the weights of the cubes under it. Vertices at the same place get the same weights, so seams between pieces stay shut.
3. The weights are fitted so that plain skinning bends like Maya's Delta Mush would: elbows and knees keep more of their volume and do not crease as hard. No deformer is made, and nothing is left in the scene.

| Key | Means |
|---|---|
| `bound`, `skin` | The new skin cluster, `<mesh>_skin`. `bound` is absent when the mesh had a skin. |
| `after` | `influences` with weight and `most_per_vertex`. Only joints that got weight are put into a new cluster. |
| `outside` | Joints with no flesh around them: weapons, or a skeleton that does not fit the mesh. |
| `stand_ins` | `fit_arm for arm`: `arm` is not in the skin, and `fit_arm`, in the same place, holds its flesh. |
| `helper_joints` | Helper joints that got their share of the skin, those of the rig and those of `--helpers`. |
| `helpers` | Other joints that stand on a joint or along its bone. The bone they stand on holds the flesh. |
| `face` | The last joints of the face (jaw, eyes, brows) that hold no skin: it stays with the head. An eyeball that is a piece of its own follows its eye joint. |
| `ends` | Tip markers, joints with nothing below them that stand at the end of the flesh. |
| `idle` | Joints that should hold flesh and got none: other bones run closer to it. Look at them. |
| `issues` | What the skin report warns about, and joints the skeleton runs through but the skin does not have. |
| `unreached` | Vertices with no flesh under them (thin fins, eyelashes). They follow their neighbours; a loose piece follows the nearest flesh. |
| `next` | `--bend -o` for the extreme poses, and a command that bends one joint and draws its weights. |

`--skip weapon_r,eye_l` names joints inside the body that must hold nothing; the joint above takes their flesh. `--max N` allows N influences per vertex (default 4).

What it does not do:
- Clothes in a mesh of their own: a shirt has no inside. Bind the body, then `--copy-from BODY`. Clothes combined into one mesh with a whole body are fine: the body is bound as if it were bare, and the clothes take their weights from its skin the way `--copy-from` does. The reply counts them in `clothes` (`verts`, the `first` one, `hard_pieces`).
- Weights for the face: a jaw or a brow gets no skin of the head. Paint it, or use blend shapes.
- Weights for helper joints that do something else than half of a bend or a share of a roll: a muscle joint, a fold joint. They are named in `helpers`.
- A piece whose faces look inwards while the rest of the mesh is right: its vertices come back as `unreached`. Reverse its normals first. A mesh that is inside out as a whole is fine.
- A part that runs deep through another part of the same piece is taken for a hole there, and a bone in it is reported as `outside`. Hands that only touch or dip into the hips are fine.

A body of 3,000 to 30,000 vertices takes 5 to 20 s, one of 120,000 about a minute and 1 GB of memory. The command needs the scipy that `bmaya install` brings.

## Edits

Every edit is one undo step in your own undo chunk (`bmaya undo` takes it back), and the reply has:
- `changed`: how many vertices got different weights;
- `pruned`, `capped`, `normalized`: counts for those steps;
- `after`: `influences` and `most_per_vertex`;
- `issues`: what is left.

| Flag | Does |
|---|---|
| `--load FILE` | Sets the weights from a file. |
| `--copy-from SRC` | Each vertex takes the weights of SRC's skin under it: for clothes on a body and for a remeshed copy. See below. |
| `--hard WHICH` | With `--copy-from`: the pieces that move as one. `auto` (default), `none`, `all`, or `vtx:12,300`. |
| `--mirror AXIS` | With `--copy-from`: SRC's mirror image. Alone: one half of the mesh onto the other. |
| `--prune [MIN]` | Drops weights under MIN (default 0.01). A vertex keeps its biggest weight. |
| `--max N` | With an edit: keeps the N biggest weights per vertex. |
| `--normalize` | Makes each vertex's weights add up to 1. |

The steps run in that order. The vertices an edit sets are always normalized; `--normalize` alone normalizes every vertex. `--max` alone only changes the report's threshold. To cap the influences without any other edit, pass `--normalize --max 4`.

**A mesh with no skin** is bound by `--load` and `--copy-from` to the joints the weights name. The cluster is called `<mesh>_skin`, with `maximumInfluences` set to `--max` or 4. The reply says `bound`. Joints that the weights name but the cluster lacks are added with zero weight and listed in `added`.

**Copying** reads SRC at its bind pose: the cluster's input mesh, not the deformed one. The skeleton may stand in any pose while you copy onto a skinned mesh. For a mesh without a skin, its points as they are now are matched against SRC's bind pose. The copy is therefore refused while SRC's skeleton is posed: the new mesh would be bound in another pose. On a remeshed copy the result matches Maya's `copySkinWeights` with closest point and name association to 1e-6. A mesh that does not overlap SRC is refused.

On clothes the closest point is often the wrong one: between legs that stand together it is the other leg, under an arm the ribs, and the cloth tears into webs when the limbs part. So a vertex takes the weights of the skin only where the skin is near (5% of SRC's size) and looks the same way. Everywhere else, and where the cloth spans an armpit or the crotch, the weights go on smoothly along the cloth from the vertices that were sure. The lining of thick cloth gets the weights of its outer side. `verts` counts them: `from_skin`, `along_cloth`, `lining`, `hard`.

Small closed pieces, like buttons and buckles, get one set of weights each, that of the cloth they lie on, so they do not bend. `hard` lists them with a vertex, the size and the joints. `--hard vtx:12,300` makes exactly the pieces that hold these vertices hard, `--hard all` every piece of the mesh (armour), `--hard none` lets everything bend.

**Mirroring** reflects positions across the plane through 0 on the axis (`x=12.5` moves the plane), the plane that `mirrorJoint` uses. Joints pair by name:
- the tokens `l`, `r`, `left`, `right`, `lf`, `rt` in any case, between `_ . : - |` or spaces (`hand_l`, `L_hand`, `Bip01 L Hand`);
- otherwise `Left` or `Right` at the start of a word (`mixamorig:LeftArm`, `leftFoot`).

A joint without a pair (`spine`) stays itself. The reply counts `paired` names and lists the `unpaired` ones.

Within one mesh the sign names the source half: `--mirror +x` copies +x onto -x. Vertices on the plane are left alone.

Weights are written through `MFnSkinCluster.setWeights` inside a small command from `plug-ins/bmaya_undo.py`, which the bridge loads on first use. In a Maya with a window Maya may ask then whether to trust that plug-in ("Untrusted Plugin Loading"); the command waits until someone answers. That command is what puts the write in Maya's undo queue. Writing 50,000 vertices takes about 0.3 s, against about 10 ms per vertex with `skinPercent`.

## How a body bends

What makes a bend good is the volume it keeps. Weights put every patch of skin with its own bones, and they cannot do more: a skin that follows two bones gets thin where they fold. [Helper joints](#helper-joints) give a part of the volume back, [corrective shapes](#corrective-shapes) the rest. That is how good rigs are built. Skin may go into itself inside an elbow, a knee, an armpit or a fist, as flesh presses on flesh there, so nothing here counts it as a fault.

At 140 degrees, percent of the volume that is left:

| | Weights of `--bind` | and `--helpers` | and `--shape` |
|---|---|---|---|
| Elbow of a game character | 63 | 69 | 89 |
| Knee of the same | 79 | 93 | 98 |
| Elbow of the body of [MHR](https://github.com/facebookresearch/MHR) | 70 | 74 | 96 |
| Knee of the same | 74 | 77 | 94 |

`bmaya skin NAME --bend` answers one question: where does this skin break when the body moves. It finds the joints, takes about 30 extreme poses, measures the skin in each and puts the scene back. A body of 10,000 vertices takes 5 to 15 seconds.

```
bmaya skin body --bend --save before.json     # measure, keep the numbers
bmaya skin body --load fixed.json             # edit the weights
bmaya skin body --bend --against before.json  # what got better, what got worse
```

The poses are arms up, to the side, forward, down and back, elbows at 90 and 140 degrees, wrists down and up, a fist, legs forward, to the side and back, a squat, knees at 90 and 140, feet up and down, the head and the spine four ways each, and rolls of the upper arm and of the forearm. They are set in world directions from the bind pose, so the same poses come out for any joint names, joint axes and any way the body faces.

The scene itself is posed, so helper joints that follow the skeleton, dual quaternions and shapes a pose switches on count too. Keys, constraints, IK, locks and limits are taken off for that time and come back as they were. The frame, the selection and the undo queue stay.

### The sheet

`-o bends.png` draws the result into one picture, with or without `--against`:

```
bmaya skin body --bend -o bends.png
bmaya skin body --bend --against before.json -o bends.png --size 2880
```

- The body stands in the poses that hurt its skin most, up to four. When nothing is over 1.5 these would be poses near rest, so the sheet shows the deepest ones instead: arms up, elbows and knees at 140 degrees, a squat. `--poses fist,leg_front` names the poses, up to four, whatever the skin does there; a wrong name lists them all. Skin that is worse than usual has a color, from pale orange at 1× to dark red at 4× and more.
- Under them is a close-up of each of the worst troubles, at different places first. The camera takes the side the bad skin is seen from; when another limb is in the way from every side (a hand stuck in a thigh, a waist behind a hanging arm), that limb is cut away and the last line of the sheet says so. Lines lead to the spot on the body and from the names of the bones to the bones, each with its share of the weight. Under a close-up are the numbers, the `advice` and the `fix` of that trouble; the bones the advice names have dark names. A place no worse than usual says so and has no advice.
- The list on the right has the troubles that are worse than usual, numbered as `n` in the reply; those with an orange number have a close-up, and the reply names them in `pictured`; `drawn` has the pose, the place and the score of every close-up. The verdict beside the name goes by the same limit as `next`: 1.5 times usual. Under it is the table by place. A number worse than usual stands on its color.
- With `--against` the old numbers are in blue, and the lists under the table say what got worse than usual and which troubles got better, with the number of changes that stay within usual beside them.

Every number on the sheet is the rounded one from the reply. `--size` is the width of the sheet, 1920 when left out, from 1280 to 3840.

### The reply

| Key | Means |
|---|---|
| `joints` | `roles`: how many joints were recognised. `by_shape`: those found by the build of the limb, not by name. `missing`: roles nobody fills. `no_role`: joints that move skin and were left alone. `follow_others`: helpers the scene moves by itself. `stuck`: joints that did not reach their pose. |
| `places` | A row per part of the body, the worst first, with the worst value of each measure over all poses (for `volume`, the worst against what is usual in that pose). `twist` is the score of the worst roll. With `--against`, `was` has the old numbers. `also` is the other side when it is about as bad. |
| `worst` | Each trouble at its worst pose: `n` (its number, also on the sheet), `spot` (the side of the joint), `usual`, `score`, `verts`, `bones`, `advice` (what to do, in words) and `fix` (the command, where one helps), both only for what is worse than usual; with `--against` also `was`, the old value in the same pose. `--limit` sets how many (default 5). |
| `degrees` | Beside a `pose` that turns a joint by an angle its name does not tell: `forearm_roll_in` is 80. The sheet writes it after the name. |
| `helpers` | What weights alone do not hold and which [helper joints](#helper-joints) do; without twist joints in the forearms also how thin the wrists get when a hand turns over farther than the poses do. No such field: none are needed. |
| `next` | The command to run now. |

| Measure | Trouble | What it is |
|---|---|---|
| `volume` | `thin` | Percent that is left of the volume round the joint. It is told against a piece of the limb as long as it is thick. Skin that goes into itself counts twice, so a deep fold is no loss. In the roll of an arm it is what the narrowest ring of the limb keeps. A mesh with only a patch of skin at the joint, or a sleeve that ends there, has no such number. |
| `bulge` | `bulge` | How far the skin moved off its bones, in percent of the limb's radius. A swollen knee can keep its volume, so this is measured on its own. |
| `crease` | `crease` | By how many degrees the sharpest edges folded. |
| `stretch` | `tear` | How many times the worst edges grew. |
| any but `bulge`, in a roll | `twist` | A wrist or a shoulder wrung like a cloth. |

`bones` holds the mean weight of the joints on those vertices, first the one that carries them farthest from where their own bone would. `advice` goes by what these joints have to do with the place:

| Trouble | `advice` | `fix` |
|---|---|---|
| A joint that has no business there: another limb, another finger, a neck that holds the skull | Move its weight to the joint the skin belongs to | `--fix` of the spot or of that side of the joint; `--bind` for a joint of another limb, or when the skin round it is held from afar too |
| A tear or a crease between the two joints that meet there | Blend them wider | `--fix` of that side of the joint |
| A crease inside a deeply bent elbow or knee | A shape for this pose | [`--shape`](#corrective-shapes) of an elbow or a knee at 90 degrees; none in deeper bends |
| `bulge` with no such joint | More weight to the joint the skin belongs to | `--fix` of that side of the joint |
| `thin` elbow or knee | A helper joint that takes half of the bend; where it has one, a shape for this pose | `--helpers elbow` or `knee`, then `--shape` at 90 or 140 degrees |
| `thin` wrist or ankle; an elbow or a knee that folds flat as paper | Narrow this bend | `--fold` with `--width 1,1`; none when it is only a little thin |
| `thin` elsewhere, wrists and ankles too when little is missing | A shape for this pose; when it is very thin, bind anew | `--shape` of a shoulder with the arm behind, a hip with the leg to the side, a wrist bent up, an ankle with the foot down; `--bind` when very thin |
| `twist` that loses volume | A twist joint that takes part of the turn; mend the weights first where much of the skin there is held from afar: it would crease | `--helpers twist`, for a wrist or shoulder that has none yet |
| Any of these between the thighs | No `--fix` mends it: a shape, or leave it. `--shape hip_l=leg_side` takes some of a bulge there on some bodies | none |
| A tear, a crease or a bulge of fingers, the spine or over the neck that no zone mends | What to paint, by hand | none |

A `fix` is there only where it made such a trouble smaller on real bodies; between the thighs, over the neck and along the spine a zone moves the damage instead of mending it. For the other poses `--shape` can be tried: it helps some skins there and refuses when it would do harm. `--fix` tells whether another pose got worse, and `bmaya undo` takes it back. `--bind` gives the whole mesh new weights but for [hand work](#hand-work). In a skin bmaya did not make (`by_hand: null`) it cannot tell hand work, and those weights go too: ask first. `next` says which of the two it is. It names the weights first, helper joints after them, shapes last.

`score` puts the measures on one scale: 1 is `usual`, 2 is twice as bad. For the volume that is what good rigs still lose, a studio rig with corrective shapes and a finished game body with half joints; weights alone mostly score over 1 at an elbow and a knee. For the other measures it is what the hand-made skins of three bodies come to in that place on average. Single places of those three score up to 4, so a high score says where to look first and is no verdict. For a verdict compare with your own `before.json`.

### The body under its clothes

`bmaya skin SHIRT --bend --over BODY` puts BODY into the same poses and names where it comes through SHIRT. Both have to hang on the same skeleton. Only what somebody could see is told: a crease that the clothes themselves cover, or skin under a second garment, goes into `note`.

Three commands dress a skinned body: `bmaya skin SHIRT --copy-from BODY` for the weights, `bmaya transfer BODY SHIRT --follow` for its corrective shapes when it has some, and this one for the check. Without the shapes the limb that they fill comes out through the cloth; `next` says so.

| Key | Means |
|---|---|
| `worst` | One row per place, the deepest first: `place` and `spot` as in `--bend`, the `pose`, the `depth` in scene units, the vertices of the `body` that came out and of the `cloth` that sank (`cloth_near`: the cloth over them, when none sank), and the other poses in `also_in`. |
| `at_rest` | Vertices that are through at the bind pose already. They are not in `worst`: move that cloth out first. |
| `watched` | How many vertices of the body lie under the cloth, and of the cloth over the skin. |
| `next` | Shallow places lie too close: delete the skin that is always covered, or move the cloth out before the skin. The move helps where the skin swells; in a crease cloth that stands farther off only folds deeper. Deep ones have weights that do not match the body: `--copy-from BODY` again, or `--fix vtx:...` with the vertices at hand, and `--free` when they were painted by hand. |

`-o over.png` draws up to four of these places, the deepest first: the whole figure and the place close by, from the side that shows it best, the clothes in dark clay and the skin that came through in color by its depth. With nothing through it draws the deepest poses.

In a game the skin that clothes always cover is usually deleted; that mends every place at once.

### Joints it does not know

Names are read first (`upperarm_l`, `LeftArm`, `Bip01 L UpperArm`), then the build of the limb. A role that nothing speaks for is in `missing`, and the poses that need it are left out. Name it: `--role arm_l=joint12,forearm_l=joint14,hand_l=joint15`. The roles are `clavicle`, `arm`, `forearm`, `hand`, `thumb`, `thigh`, `shin`, `foot` and `toe` with `_l` or `_r`, and `pelvis`, `chest`, `neck` and `head`.

### The file

`--save` writes JSON with everything: the joints, their roles, the vertices of each place, the turn of every joint in every pose, all numbers and all troubles. `--against` lists for each place and measure the pose that changed most: in `worse` what is worse than usual now, in `better` what was worse than usual before. A fix for one pose often breaks another. `within_usual` in each counts the changes that stay within what hand-made skins do. The two meshes may differ in topology; `note` says so.

## Fixing one place

`bmaya skin NAME --fix ZONE --bones JOINTS` gives a bad place new weights. You decide what the place is and which joints may pull it; the command does the vertices. It takes the weights round the zone, and those of pinned vertices, and carries them on inward with the slope they come in with. No joint outside `--bones` gets weight there, and no vertex outside the zone changes.

```
bmaya skin body --bend                                        # shoulder_l under: tear, score 7.7
bmaya skin body --fix shoulder_l:under --grow 5.2             # lists who holds the skin round it
bmaya skin body --fix shoulder_l:under --grow 5.2 --bones upperarm_l,clavicle_l,spine_02,spine_03
bmaya undo                                                    # one step takes it back
```

| Flag | Does |
|---|---|
| `--fix ZONE` | A place of `--bend`, whole (`shoulder_l`) or one side of its joint: `over`, `under`, `front`, `back`, `outer`, `inner`. `shoulder_l:under` is the armpit, `hip_l:inner` the groin. Or `selection` (vertices, edges, faces), `vtx:0:20,45`, `near:JOINT:RADIUS`, `JOINT=SHARE`. `+` adds zones up. |
| `--bones J,J` | The joints that may pull the zone. Name helper and twist joints too when the skin round it has them: a joint you leave out makes a step at the border. |
| `--grow D` | Widens the zone by D scene units along the surface, so an arm beside the body is not taken in. A place of one side does not widen into the other: `hip_l:inner` stops at the right leg. |
| `--pin ZONE` | Vertices that keep their weights exactly; the rest of the zone passes into them. |
| `--mirror x` | Fixes the mirror image of the zone too (`x=12.5` moves the plane), with the joints of that side. Two zones that meet in the middle are solved as one. |
| `--max N` | Influences per vertex in the zone. By default as many as the skin round it has, and at least 4. |

The zone has to cover all of the damage: what it leaves out is carried in as if it were good. A side of a joint alone is usually too small, so start with the `--grow` that `--bend` suggests, the radius of the limb. Much wider than the damage is no good either: the bend spreads, and a groin or a knee gets too full. `next` tells which it looks like; the poses are the proof.

In a groin leave out the joints of the other leg, as the list of joints says: their weight would be carried over into this thigh, and it bulges when the leg goes aside. If both thighs are bad where they meet, name both: `--fix hip_l:inner+hip_r:inner`, with the joints of both.

### The reply

| Key | Means |
|---|---|
| `zone` | How many vertices got weights, how many were pinned, and how many of them each place of the body has. |
| `bones` | The mean weight of each joint in the zone, before and after. |
| `border` | The most weight that changes hands along one edge across the border (0 to 1), `was` and `now`, and along the edges just `outside`. Hand-made skins reach about 0.6 at an armpit. `others` are joints that hold the skin next to the zone and are not in `--bones`. `other_side` is the change where the zone meets skin of the other arm or leg, which is steep in a good skin too. `goes_over` says that the damage seems to go on there. |
| `poses` | The poses of `--bend` before and after. `verdict` says whether the edit was worth it. `WORSE` with the pose that suffered most: undo it. `BETTER on the whole`: what it spoiled is less than half of what it mended, and both are named. Changes that stay within the usual of hand-made skins do not count. `score` is each place of the zone; `better` and `worse` list single measures, as `--against` does. |
| `notes` | Where weight came from when the border could not say: see below. |
| `next` | Undo and widen the zone, add a joint, or go on. |

**A joint that nobody round the zone holds** has no weight to carry in. It comes in by distance to its bone and pulls the less the farther it is, which gives a twist joint its middle of the forearm back. One that is far away gets nothing. The reply says which it was. Naming a joint allows it to pull; it does not force it.

**A loose piece** in the zone (a button, a finger made apart) has no border. It takes the weights of the three nearest vertices of the skin.

**What it cannot do.** The skin round the zone is the only source, so a body whose binding is bad all over is not mended place by place. A wide zone over an elbow or a knee spreads the bend over all of it. When the skeleton is not that of a body, the weights are made all the same and the poses are not compared.

The solver needs scipy, like `bmaya wrap`; `bmaya install` adds it.

## Setting the width of a bend

`bmaya skin NAME --fold JOINT` sets how wide the skin passes from the upper bone to the lower one, and where the middle of that passage lies. It mends a passage that is much too wide or too narrow; a good one still gets thin in a deep bend, and that is the work of helper joints and shapes.

```
bmaya skin body --fold knee_l                                 # the passage it has now
bmaya skin body --fold knee_l --width 1,1                     # as wide as the limb is thick
bmaya skin body --fold knee_l --width 1.2,0.8 --inside 0.6,0.6 --mirror x
bmaya undo                                                    # one step takes it back
```

| Flag | Does |
|---|---|
| `--fold JOINT` | The joint that bends (the shin for a knee, the hand for a wrist) or its place in `--bend`: `knee_l`, `elbow_l`, `wrist_l`, `ankle_l`. Several with commas: `index_02_l,index_03_l`. Shoulders and hips turn every way and are refused: `--fix` mends those. |
| `--width UP,DOWN` | How far the passage reaches from its middle up the one bone and down the other, in radii of the limb. One number stands for both. |
| `--inside UP,DOWN` | The same for the inside of the bend, where the skin folds in; the width passes evenly round the limb from one side to the other. Without it the inside is like `--width`. |
| `--shift N` | Moves the middle down the limb by N radii, up with `--shift -0.3`. `--shift=-0.1,0.3` moves the outside and the inside apart (a pair that begins below zero needs the `=`). |
| `--mirror x` | Does the joint of the other side too, found by its name. |
| `--max N` | Influences per vertex, at least 4. A vertex with no room for a second bone goes whole to the one that has more of it; `notes` counts them. |

With `--width` and no `--shift` the middle lies at the joint. With `--shift` or `--inside` alone, what you do not name stays as the skin has it.

A narrow passage keeps the volume and folds sharply; a wide one is soft and gets thin, like a bent hose. So `thin` and `bulge` in `--bend` ask for less, `crease` and `tear` for more, and `next` says which it is. 1,1 is a fair start for a limb without helper joints. With helper joints that make half of the turn the passage between the two main bones matters less. At a finger that has one or two edge loops at the joint the width changes little: `--check` says where loops are missing.

Because the widths are radii, the same call bends a child and a giant alike. `radius`, `reach` and `reach_inside` give them in scene units, counted from the joint: `[-5.1, 5.1]`.

**What changes.** At every vertex the two bones divide what they held together before; their sum, all other joints and the skin of other limbs stay. A bone is its joint and the twist joints along it that move as it does, listed in `upper` and `lower`; each keeps its part of it. Joints that turn part of the way keep their weights and are listed in `kept`, and so do joints with locked weights. A weight depends on the place along the limb, so an edge loop square to the limb gets one weight, and a slanting one passes evenly.

**What was there.** `was.set` gives the old passage as options. `off` is how far the real weights were from that shape on average: near 0 the options bring them back, above 0.05 only `bmaya undo` or a file from `--save` does.

## Corrective shapes

Some bends cannot be right with weights alone: an elbow at 140 degrees ends flat, a raised shoulder sinks in, the seat thins out in a squat. `bmaya skin NAME --shape PLACE` makes a blend shape target that gives the skin back what the bend took.

```
bmaya skin body --shape elbow_l --mirror x      # in the pose that is worst there
bmaya skin body --shape hip_l=squat             # in a pose of --bend
bmaya skin body --shape knee_l=110              # at an angle
bmaya undo                                      # one step takes it back
```

| Flag | Does |
|---|---|
| `--shape PLACE` | `shoulder_l`, `elbow_l`, `wrist_l`, `hip_l`, `knee_l`, `ankle_l`, or the joint that bends there. `=POSE` is a pose of `--bend`; `=DEGREES` an angle, for elbows and knees counted from a straight limb, for wrists and ankles from the bind pose. |
| `--mirror x` | Makes the same shape across the plane x = 0. |
| `--role`, `--limit` | As with `--bend`. |

**What it aims at.** The flesh round the joint is let go like rubber: it stays on its bones and settles where it is strained least. That form is a goal, not the truth, so only the part round the joint is taken, smoothed and faded into the skin beside. Elastic flesh keeps its form and not its volume, so the skin is then pushed outward until the limb is full again. Several such shapes, softer and weaker ones, are tried; the one that comes nearest without corners wins. Then all poses of `--bend` that feel it are measured, and it is felt less far from its pose until none of them gets worse than hand-made skins are. `in_pose` has the place before and after: the distance `from_elastic`, volume, bulge, crease and stretch.

**When it refuses.** The error names the measure that would get worse, and nothing changes. Usual reasons: too few edge loops, so that a fuller form only folds sharper; skin torn or held by wrong joints next to the place (`--fix` or `--fold` first); clothes and other thin meshes, which have no inside (give them the shapes of the body with `bmaya transfer BODY SHIRT --follow`); dual quaternion skinning. Fingers, the neck and the spine take no shape.

**How it comes in.** The weight follows the direction in which the bone points, seen from the joint above, not rotate channels: no Euler flips, a twist does not touch it, and keys, IK, constraints and a turned character all work. `comes_in.degrees` says from which bend it starts and where it is whole; bent much further, it fades again. In Maya these are two vector products, an angle and a curve, so the scene opens without bmaya.

**The target** sits before the skin, in the blend shape that is there already (a face, say) or in a new `body_blendShape`. Its name is the pose and the side, `elbow_140_l`. Other targets and their weights stay. `max_move` is how far it moves the skin in the pose. It can be sculpted further with Maya's tools: bend the joint, press Edit in the Shape Editor. A target that was sculpted is never replaced; rename it to have a new one made beside it.

**Order.** Shapes come last. They are made on top of whatever deforms the skin, so weights or helper joints that change later leave them `stale`: `bmaya skin body` says so and names the call that makes the shape anew. `--replay` makes them again after the binds and folds. A second shape for the same joint is made on top of the first: an elbow or a knee takes two, at 90 and at 140 degrees.

**Export.** `bmaya export FILE.fbx --animation` and `FILE.glb --animation` write the target and its weight, baked per frame. An engine that blends poses itself plays the baked curve, it does not drive the shape from the joint. A clip of the Game Exporter carries the curve only when its selection set has the mesh in it, not just the joints. `bmaya views --style zebra --shapes` cannot set a driven weight and lists these targets as `unchecked`: pose the joint instead, with `--with shin_l.rx=120`.

## Hand work

An artist corrects a bind with a brush. The next `--bind`, `--fix`, `--fold` or `--helpers` keeps what was painted:

```bash
bmaya skin body                              # by_hand: how many vertices, and where
bmaya skin body --bind hips                  # new weights for all but those
bmaya skin body --bind hips --free shoulder_l   # and for the painted shoulder too
bmaya skin body --free all                   # nothing is held any more; no weight changes
```

bmaya keeps with the skin the weights it gave last. A vertex whose weights differ from them now by more than 0.002 was changed by somebody else, and counts as hand work from then on: painted, smoothed, or set by a script. The skin beside such a vertex comes to it within a few edges, so no step appears. Where bmaya gives the same weights as before nothing beside it changes, and an edge the artist left sharp stays sharp.

- The record is one string attribute on the skin cluster, `bmayaSkin`, about 7 bytes a vertex. It is saved with the scene, undone with the edit, needs no plug-in to open, and does not get into an FBX or glTF.
- `--free ZONE` takes the zones of `--fix`: a place of `--bend`, a joint, `vtx:`, `near:`, `selection`, joined with `+`. With `--fix`, `--fold` and `--helpers` it frees only what these change.
- `by_hand: null` means that nobody can tell: the skin was made in Maya or by an older bmaya, or the mesh is another one now. A `--bind` there replaces every weight, as it always did, and says so in `by_hand.notes`. A `--fix` or a `--fold` starts the record, and what is painted after it is hand work.
- `--load`, `--copy-from` and `--mirror` bring weights that you chose, so they do replace hand work; `by_hand.replaced` counts it. What `--mirror` copies from hand work is hand work on the other half too. `--prune`, `--max` and `--normalize` trim every vertex and hold the same ones as before.
- A joint may get another name: the record goes by its number in the skin. When a joint was deleted, `lost_joints` names it as bmaya last knew it, with the hand work it held; a bind scales up what the other joints have there. A vertex that the deleted joint held alone gets new weights.

### A changed mesh

```bash
bmaya skin body_new --replay body            # the skin of body on a mesh with other loops
bmaya skin body --replay                     # the same steps again on one mesh
```

`--replay OLD` does the steps of OLD on a mesh without a skin that stands at the same place: the bind on the same joints, then the fixes, folds, helper joints, shapes and edits. The hand work of OLD goes to the same places of the surface, only where the surface faces the same way, so it does not jump from finger to finger. Vertex numbers in the steps are found by place too. The reply lists every step with the vertices it `changed` and the `verdict` on the bends.

`issues` names what did not go over:
- a step that could not be done, with the reason; the others are done;
- hand work with no place on the new mesh (`by_hand.no_place`);
- hand work that was on a joint which is gone;
- a corrective shape that was sculpted by hand on OLD: the new mesh gets it as bmaya makes it.

OLD has to be bound by bmaya and stand at its bind pose. For a skin that came from elsewhere there is nothing to do again: `--copy-from OLD` takes its weights as they are.

Loops may also be cut into the skinned mesh itself. Bake them first (Edit > Delete by Type > Non-Deformer History, or `cmds.bakePartialHistory("body", prePostDeformers=True)`); vertices between painted ones then count as painted.

## Helper joints

A skin that follows two bones loses its volume where they fold or wring: an elbow bent to 140 degrees goes flat, a forearm rolled by 80 degrees narrows at the wrist. No weights mend that. `bmaya skin NAME --helpers` adds joints that do.

```
bmaya skin body --bend                       # helpers: weights alone do not keep the shape there
bmaya skin body --helpers                    # elbow, knee, twist: both sides, one undo step
bmaya skin body --bend
bmaya skin body --helpers off                # takes them out again
```

| Kind | Adds |
|---|---|
| `elbow`, `knee` | A joint in the place of the elbow that follows half of its bend. It shares the skin on the outer side; the fold inside stays with the two bones. |
| `hip`, `shoulder` | The same for the thigh and the upper arm: the buttock and the outer hip, the back of the shoulder. Only when you name them: they gain little, and the crease can get sharper. |
| `finger` | The same as for the elbow on every bend of the fingers. Only when you name it: about thirty joints more. |
| `twist` | Two joints along each forearm, upper arm and thigh that share out the roll. |
| `wrist` | Of these the ones along the forearms alone. |

Any of them takes a side: `elbow_l`, `wrist_r`. Without a kind you get `elbow`, `knee` and `twist`. Each helper is a joint more on every character in the game, so `--bend` says which ones a body needs (`helpers` in its reply), and nothing is added until you ask.

What `bmaya skin body --helpers` keeps of the volume, on two game characters bound with `--bind`:

| Pose | First | Second |
|---|---|---|
| Elbow at 140 degrees | 79 → 91 % | 63 → 69 % |
| Knee at 140 degrees | 76 → 91 % | 79 → 93 % |
| Forearm rolled by 80 degrees, its narrowest ring | 65 → 90 % | 61 → 86 % |

**Hands that turn over.** `--bend` rolls a hand by 80 degrees, as far as it gets against the forearm by itself. In a game the whole turn often lands on the wrist joint. A skin without twist joints is wrung there: what is left of the thickness of the wrist at its narrowest:

| Roll | 80° | 120° | 150° | 180° |
|---|---|---|---|---|
| Without twist joints | 77 % | 52 % | 32 % | 13–22 % |
| With them | 95 % | 88 % | 82 % | 75 % |

The score cannot tell this, because no pose of the hand-made skins goes so far; `helpers` in the reply of `--bend` says it for your body. `--helpers wrist` is enough for it.

**They follow by themselves.** Core Maya nodes read where the bones are and turn the helper, so it works under controls, IK, constraints and keys, and there is nothing to key. The roll is read from a quaternion, not from an Euler angle, so it does not jump anywhere between half a turn one way and half a turn the other, however the wrist is bent. Bones that stretch carry their helpers along. No plug-in is needed.

**They go into the game.** They are joints under the bones they help, named the way the skeleton names its own (`lowerarm_l` gets `lowerarm_half_l`, `LeftForeArm` gets `LeftForeArmTwist1`). `bmaya export` to FBX or GLB with `--animation` bakes their motion.

**The mesh does not move** in the bind pose, and weights come only from the two bones of a helper. Where a vertex would get more than `--max` influences (default 4, or as many as the skin has), its weakest goes; a weight below 0.001 goes too, because an FBX file would drop it.

**A folded limb stays round.** The half joint gives back a part of the volume, not all of it: with more, the row of vertices in the middle goes out alone, and the knee comes to a point. A [shape](#corrective-shapes) on top gives the rest. A bend that keeps all of its volume already gets no helper; `skipped` says so.

**The reply** lists the new `helpers` with their parent, their `share` of the turn (below 0 for a joint that lags behind the bone it is on) and how many vertices they hold. `skipped` says why a place got none, for example because the rig has a helper there, the bend is full or there is too little skin round the joint. A second mesh on the same skeleton, like a suit, takes the joints that are there: run the command for it too.

**`--helpers off`** gives every vertex the weights it had before, to the last digit. What the artist painted before `--helpers` stays as it is, unless you free it (`--helpers --free ZONE`). A vertex that was painted since keeps that, and only the helper's share goes back to its two bones (`by_hand.given_back` counts those). A joint that another mesh still uses stays. Helpers that came with the rig are not touched.

**Helpers of the rig itself.** `--bind` and `--helpers` turn the joints for a moment and look who follows: a joint that takes half of a bend, or an even share of a roll, gets the skin a helper made here would get. So on a rig with half and twist joints `--bind` alone is enough, and `--helpers` adds only what is missing. Half joints of the fingers and the palm are known too.

`bmaya skin NAME --bind` on a skeleton that has these joints gives them the same share again. Orient the joints of a skeleton (`bmaya bones --orient`) before you add helpers.

They do not replace good weights: mend a torn armpit with `--fix` first. A leg lifted far to the side loses its hip to the way a skin works there, and a half joint gives back very little of it.

## The skin of two scenes

A rig edit can leave every joint where it was and still move the skin, for example when a helper joint gets another parent. So compare the skin itself:

```
bmaya diff --clip walk,run --row "leg_l_ctrl.ty=40 leg_l_ctrl.tz=30" --save before.npz   # the scene before
bmaya diff --against before.npz -o worst.png                                             # the scene after
```

`--save` writes the world points of the meshes you name, or of every visible one, on each frame of the clips (or of `--frames`) and in each `--row`, a pose of held values. `--with` holds a value in all of them. Without any of these it saves the pose the scene stands in. The file stays under about 100 MB and the call under about 70 seconds: when there are more frames than that, it takes fewer, evenly spaced, and `thinned` says how many. The comparison thins them in the same way when it needs more than about 35 seconds, which happens with dense meshes of different faces; see `states`.

`--against FILE.npz` takes the same poses here. Neither scene is changed.

| Field | Meaning |
|---|---|
| `worst` | The places that are off, up to three separate ones per mesh, largest first: `mesh`, `state` (the clip and frame, or the pose), `distance`, `vertex`, `at` and `was` (where the point is and where it was), `span` (how wide the place is), `near` (the joint that moves the vertex most). `parent` is there when that joint had another one, `joint_is_new` when it did not move the skin before, `whole` when the mesh moved as one piece. |
| `meshes` | Every mesh compared, with its `largest` distance. `by` is `vertices` when the faces are the same, else `surface`: the distance between the two surfaces, listed from a thousandth of the size of the mesh. On a dense mesh `measured` says that only every so many vertices were looked at. |
| `clips` | Clips that stand on other frames here (they are paired by their place in the clip) or that this scene lacks (`here: null`: the frames of the file are used). |
| `missing` | Poses that could not be taken here, each with the reason: an attribute that is not there, locked or driven, or a clip that is shorter. |
| `unpaired` | Meshes without a partner. They pair by name, whatever the namespace and the group. One mesh named here is compared with the only one of the file whatever it is called. |
| `tolerance` | Less than this is noise: two scenes never count one pose to the last digit. |

`-o` has a line for each of the three worst places: the old skin, the new one in the colors of the distance with a line from the old place to the new one, and the whole figure.

## Pictures

- `bmaya views NAME --style weights --joint J` colors each vertex by J's weight, dark blue for none through green and yellow to red for all, blended across the faces and lit like `parts`. Meshes without a skin are grey.
- `--style influence` gives each influence a color and blends them by weight; the legend and `influences` list the joints with the most vertices first. Past 12 influences colors repeat and `note` says so.

Both draw the deformed mesh, so posing the skeleton with `bmaya exec` first shows the deformation too.

A copy or mirror whose meshes only partly overlap is slow: every vertex farther than 5% of the source's size takes an unbounded closest-point search (about 0.3 ms each). Line the meshes up first.
