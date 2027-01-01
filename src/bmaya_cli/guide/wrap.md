# Wrapping one mesh onto another

`bmaya wrap BASE TARGET` bends BASE onto the surface of TARGET, as ZWrap or Wrap3 do: BASE keeps its vertex order, UVs and topology, TARGET can be anything (a scan, a dense triangle soup from a generator, another artist's body). It needs scipy, as `skin --bind`, `--fix`, `--fold` and `--shape` do: `bmaya install` brings it.

## Which job is it

Find yours, run the plain command, open the sheet: under each row of the result it shows TARGET from the same sides. Points come second, and only for a place the sheet shows wrong: on a wrap that was right they make it worse. Do not write a solver, a projection or a shrink-wrap of your own: the reply says what to change (`fixes`), or that TARGET does not fit this BASE. Not right: `bmaya undo`, then again.

**A body onto a body** (a scan, a generated one)

```bash
bmaya wrap body scan -o check.png
```

Look at the hands, the armpits and the face. Clothes and hair on the scan are skin to the wrap: delete them first. A finger went into its neighbor, an arm into the body: `bmaya undo`, then points there and nowhere else, `--add hands -o pairs.png`, `--accept index_tip_l,middle_tip_l`, and wrap again. An arm in another pose: `--add body`, and `--accept` only what you checked.

**A head onto a head**

```bash
bmaya wrap head other_head -o check.png --views front,right
```

Eyes, teeth and brows ride along, and nose, eyes and lips are found without points (`found`). TARGET has no neck: `--hold` the faces of BASE's neck, and the head still fits its body. Only the face, your own skull and neck stay: `--region` with a set of the face's faces, out to the hairline and under the jaw.

A mouth or lids open on one mesh and shut on the other need a line along each lip or lid: `--add face -o pairs.png` finds the places and the lines, `--accept lip_top,lip_bottom,mouth_l,mouth_r` keeps those of the mouth, then wrap again. `unseen` names places TARGET does not show, `no_opening` what BASE has none of: leave those.

**A hand onto a hand**: `bmaya wrap hand scan_hand -o check.png`. The fingertips are found by themselves, `found` names them. A finger in the wrong place: `--add hands -o pairs.png`, move the pair, wrap again. A hand sculpted from yours stands aside with bent fingers: the wrist tells its size; cut elsewhere or closed, say `--same-size`.

**A head, a hand or a foot onto a whole figure**

```bash
bmaya wrap hand scan -o check.png
bmaya wrap hand scan --onto "scan.f[2000:5200]" -o check.png    # you know where: faces of TARGET, or a set of them
```

BASE finds its place, turn and size by its shape. A left hand goes onto the left hand of the figure; for the right one wrap a mirrored copy (`bmaya mirror hand --name hand_r`). Something as small as an ear is seldom found on a whole head: name the faces around it with `--onto`, or set one point there.

**A bigger belly, chest or bottom, a fatter body, a face morph** (TARGET was sculpted from BASE, or is a piece that meets it)

```bash
bmaya wrap body body_fat --in-place --morph --keep shape --name fat -o check.png
bmaya wrap body bust --in-place --region chest --keep shape --name bust -o check.png    # another mesh: a set of the faces that may change
```

`--morph` is for a TARGET made from BASE, with `--region` or without; for another mesh `--region` alone. Paint `chest` wider than the new volume by a few loops. The faces grow evenly all over it: a chest 5 times larger has quads about twice as long, so add loops to BASE first if that is too coarse. Nothing on TARGET says how skin slides around a ball: a nipple or a navel goes where a set point puts it.

**Hair onto hair**: `bmaya wrap hair sculpted_hair --in-place -o check.png`. Separate locks each need their own lock on TARGET, `parts` says when they have none. A cap onto a scan with fine locks takes the outer shape only and says `coarse`.

**Clothes onto the same garment in another shape**: `bmaya wrap skirt sculpted_skirt --in-place -o check.png`. Hems and open sides go onto those of TARGET, corner onto corner, in folds too: no points for them. The top of a rolled collar is a fold, no border: set points along it. Folds finer than the polygons of BASE do not fit: `coarse` says so, and `fixes` how many times finer to cut BASE across them. Then it lies in them, deep pleats too. To make clothes follow a body that changed, use `bmaya transfer`, not a wrap.

**Thin cloth with two sides**: the same command. Each side goes onto its own; when TARGET has the outer side only, the inner one follows it at BASE's thickness (`inner_side` counts it, no distance does). Look at the hem and into a sleeve.

**Only here, or exactly there**: `--region` or `--hold` a set of faces (Masks), `--add NAME=SPEC` for a point, `--line` for a row of edges (Points).

**A rough cage onto a sculpt** (retopology: you give the loops, the wrap gives the surface)

```bash
bmaya wrap cage sculpt --in-place --on-target --symmetry --name low -o check.png
```

Build the cage in `exec` within a few centimetres of the surface, symmetric about its X axis for `--symmetry`. What the sculpt has and the cage has no polygons for does not appear: add loops there.

**The result has to stand where TARGET stands** (to carry its colors or textures over): add `--on-target`.

## How it works

1. TARGET is placed first, BASE never moves. TARGET is turned upright, sized to BASE's height (times `--scale`), stood on BASE's floor and slid onto it; `fit` tells how. A body that should be taller or shorter than BASE: `--scale 1.1`. A TARGET that already stands where it should (made from BASE, a scan aligned in Maya): `--in-place`. One of BASE's own size that only stands aside, or bows: `--same-size`; a neck or wrist cut off alike on both says that by itself.
2. When front and back fit about as well, `fit.ambiguous_facing` is true and `hint` says so: look at the sheet, and if BASE faces the wrong way, run again with `--flip`.
3. A BASE that is a part of a model finds its own place instead: its turn, its size and where it lies on TARGET, which may be the same part alone or a whole figure. An open border where BASE was cut off its model, with no border of TARGET to meet it, says it is a part. `fit.how` tells how TARGET was placed: `standing` (the rule of step 1), `aside` (only moved), `part`, `points` (three or more set points that span BASE place a part by themselves) or `given` (`--in-place`). `fit.misfit` is how far the two are off each other as placed, 0 to 1; `fit.cut_end` how the cut end of TARGET differs from BASE's in `size` and `degrees`. With a part, `--scale` makes TARGET bigger about the middle of BASE.
4. `--onto ITEMS` names the part of TARGET to wrap onto: faces, vertices, a set of them, as for `--region`. The rest of TARGET takes no part, in the numbers either.
5. When BASE fits several places about alike (a figure with two hands alike), `fit.candidates` lists them, the one taken first: `centre` in world space, `vertex` (the nearest vertex of TARGET), `scale`, `misfit`. The wrong one: `--onto`, or set one point there (`--add NAME=...`, `--set NAME=vtx:ID`). A mirrored fit is never taken.
6. The result is a new mesh named `TARGET_wrap` unless `--name` gives another (`--keep mesh`, the default), a target on BASE's blend shape in front of its skin (`--keep shape`; the target's name takes letters, digits and _), or numbers only (`--keep none`). Each run is one undo step.
7. The new mesh stands at BASE, in BASE's size: TARGET was moved to BASE for the wrap and is still where it was in the scene (`target_moved`). `--on-target` puts the new mesh onto TARGET instead. It still fits BASE as a blend shape.

## Reading the result

Distances are in percent of BASE's bounding box diagonal (on a 183 cm body 1% is about 2 cm).

- `quality.distance_p95`, `distance_max`: how far BASE's vertices stayed from TARGET. Under 0.2% is on the surface. Measured at vertices only: what a face cuts off in a crease `bmaya diff RESULT TARGET` finds.
- `quality.uncovered`: the share of TARGET's surface, in percent, that BASE does not reach (farther than 1%). For a part of a model on a bigger TARGET only its own piece of TARGET counts. Above 2% it is a problem, `uncovered`, at the BASE vertices nearest the bare spot: set points there. When the bare spots are folds finer than the polygons of BASE it is `coarse` instead, and no point mends it: `folds` gives their `width` from ridge to ridge, the `polygon` across them, how many times more `surface` they hold and how many `times` to cut BASE; `followed` says BASE was led into them, `stretched` at how many vertices faces stretch over them: no problem.
- `edge` in `problems`: an open edge of BASE (a hem, a lip, a lid) lies on TARGET but more than 1% beside the edge of TARGET it belongs to. A line along it leads it there (see Points).
- `quality.flipped`: faces turned inside out, compared with the way TARGET faces there: a belly's underside is not counted. A few in a deep crease are common, dozens a bad fit. More than before: `bmaya undo` and take out the last points.
- `quality.shear_p95`, `shear_p99`: how many times longer one way than the other the worst 5% and 1% of the faces became, against their shape on BASE. 1 is untouched; above 3 for one face in a hundred is a problem, `skewed`.
- `quality.jump_p95`: how many times a face differs in size from its neighbor, again against BASE. Above 1.3 the mesh reads as patches: `uneven`.
- `quality.bend_p95` (degrees a face is bent more than on BASE) and `growth_p99` (how many times longer the most grown faces are) are no problems by themselves.
- `problems`: up to five patches per kind, each with `kind`, the `centre` in BASE's object space, the worst vertex, a few vertex ids and `near`, the set points beside it: check those first. `ok` is true when there are none.
- `fixes`: what to do about each kind of problem, the one that causes the others first: a command, or that points will not help and what will.

`-o FILE` draws BASE wrapped, with its edges, and TARGET from the same sides under it: compare. Faces that kept their shape are light grey, skewed or uneven ones yellow, then red; purple is off TARGET (full at 1%). A stretch all faces share is not painted, the legend names it. Below both come again close up (`close_up`): the part that changed when the rest stayed, else the first problem, else the worst spot. A red dot with a number marks each patch of `problems`, in that order, and shows through the mesh. `--views front,right,back` is the default; `--size` sets the sheet's longest side. With `--keep shape` it shows BASE with the new target at full weight. A wrong fit hides in hands, feet and face first.

## Points

When BASE and TARGET are each a hand alone, a wrap with no set points finds the fingers on both meshes by itself and is led by the fingertips and the skin between the fingers it is sure of; `found` in the reply names them, `fused` the fingers TARGET has grown together. A face is led, alone or on its body, when both meshes show one: by the places both show and the wrap is sure of (nose, chin, ears, corners of eyes and mouth, lids, lips). Where both faces have an opening in the same state, both eyes open or both mouths shut, the lids and lips of BASE are laid rim on rim onto TARGET's, free to slide along it, and `found` names those rows too (`lid_upper_l`, `lip_lower`). An opening only one face shows, or one open and one shut, is left as the nearest skin puts it: set points there (`--add face`). With `--morph`, or once a point is set, nothing is found by itself.

Points pin the wrap where BASE and TARGET differ in pose: arms lower, fingers curled. Both are kept on the meshes, for the next `bmaya wrap BASE TARGET`. Only `set` points pin the wrap.

```bash
bmaya wrap body tripo --points --show overview -o o.png                 # both meshes, grids 0-1
bmaya wrap body tripo --add wrist_l=front:0.91,0.42 --add elbow_l=front:0.78,0.27 --mirror -o p.png
# p.png: per point, a crop of BASE beside a crop of TARGET; read `points`, `to_check`, `hint`
bmaya wrap body tripo --set elbow_r=crop:0.45,0.55 --accept all -o p.png
bmaya wrap body tripo -o check.png                                       # wrap with them
```

- A SPEC is `VIEW:U,V` read off the overview (`front`, `back`, `left`, `right`, `top`, `bottom`; U left to right, V top to bottom), `crop:U,V` inside that point's crop on the pairs sheet, `vtx:ID` (a vertex of BASE for `--add`, of TARGET as numbered in the scene for `--set`), or `X,Y,Z` in BASE's object space.
- `--add body` and `--add hands` find the points themselves, from the shape, with no world axes: `crown`, and with `_l` and `_r` `wrist`, `elbow`, `shoulder`, `hip`, `knee`, `ankle`, `heel`, `toe`; per hand `thumb_tip`, `index_tip`, `middle_tip`, `ring_tip`, `little_tip` (`fingers_tip` when they are one piece), the skin between two fingers as `thumb_web`, `index_web`, `middle_web`, `ring_web` (named by the finger on the thumb's side), and `wrist_thumb`, `wrist_little`. BASE may be a hand alone: its points have no side and go onto the nearest hand of TARGET. The fingertips, the skin between the fingers and the crown are sure. A joint (wrist, elbow, shoulder, knee, ankle, hip), a toe and a heel are read to a few centimetres, always come in `to_check`, and pull a body in the same pose out of shape. `other_side` in a row: it landed on the far side of the limb. A name that is taken keeps its point. The sheet starts with all pairs of one side, names beside them.
- `--add face` does the same for a face, whichever way the head is turned, alone or on a body: `nose_tip`, `nose_root`, `chin`, with `_l` and `_r` `ear_top`, `ear_lobe`, and where the mesh has the opening `eye_inner`, `eye_outer`, `lid_top`, `lid_bottom`, `mouth` (a corner), `lip_top`, `lip_bottom`. The lines `lid_upper_l`, `lid_lower_l`, `lid_upper_r`, `lid_lower_r`, `lip_upper`, `lip_lower` come with them and work once their points are set.
  - An opening is a hole in the skin, a pocket behind the lids or lips, or an eyeball or teeth that show between them. An eye sculpted into the skin and a mouth shut without a slit have none: `no_opening` names those of BASE.
  - `unseen` lists the places BASE has and TARGET does not show: `--set` one by hand or `--remove` it with its line.
  - In `to_check` always: the root of the nose, a pair that lies at different spots of the two faces, an opening that is open on one and shut on the other.
- A TARGET whose fingers are grown together (a mitten, a rough scan) gets no landings for them: `fused` names the fingers, and the sides between them keep BASE's shape.
- Points and lines stay on BASE: with the next TARGET, `bmaya wrap BASE OTHER --points` finds the landings of these names on it by shape.
- `--add` puts a point on BASE; moving one drops its landing. Each missing landing is proposed by a wrap pinned by the set points, with a `confidence` from 0 to 1; under 0.6 it is in `to_check` and drawn red. `--set` places a landing yourself, `--accept A,B` (or `all`) keeps proposals of an earlier call, `--propose` proposes every unset one again, `--remove` deletes points.
- `--mirror` adds the twin of each point named `_l`/`_r` (or `left`/`right`) across BASE's X.
- The pairs sheet draws 8 pairs, doubtful ones first; `--only a,b` picks them, `not_drawn` counts the rest.

A mouth that opens or a lid that closes needs a whole row of edges in place: next to the lower lip of a shut mouth lies the upper lip, so a wrap alone never opens it. A line does it:

```bash
bmaya wrap head scan --add corner_l=vtx:809 --add low_l=vtx:264 --add low=vtx:266 --mirror -o p.png
bmaya wrap head scan --set low=crop:0.5,0.8 --accept corner_l,corner_r,low_l,low_r -o p.png
bmaya wrap head scan --line lower_lip=corner_r,low_r,low,low_l,corner_l -o lines.png --only lower_lip
```

- `--line NAME=A,B,C` goes along the edges of BASE, the shortest way from each point to the next, along an open border when there is one. The points move onto vertices. On TARGET the line is the smooth curve through their landings, laid on the surface; the vertices between two points keep their spacing from BASE. The same point first and last closes it.
- The sheet draws each line on both meshes. When it leaves the row you meant, put one more point on it; `zigzag` counts the corners it cuts where BASE has no loop of edges that way, and such a line makes the faces worse: remove it. Three to five points do for a lip or a lid; draw the upper and the lower one apart, from corner to corner.
- A line works once all its points are set; `lines` lists each with its `edges`, `state` and `waits_for`. `--remove NAME` deletes a line and leaves its points. 
- `bmaya topo BASE --ids` lists the closed loops of BASE.

## Masks

Change one part of BASE and hold the rest, as for a chest or a face morph:

```bash
bmaya exec <<'PY'
cmds.sets("body.f[120:340]", name="chest")      # the faces that may change
PY
bmaya wrap body bust --in-place --region chest --keep shape --name bust -o check.png
```

- `--region ITEMS`: only these change. `--hold ITEMS`: these stay. ITEMS are vertices, edges or faces of BASE, a set of them, or the mesh. Several: with commas, `--hold "body.f[1:5],body.f[8:9]"`, or repeat the option.
- Held vertices come back exactly. Where TARGET stands off the border of the held part, the skin beside it goes over in a smooth passage, about seven times as wide as that step, and does not lie on TARGET there. `passage` gives `step`, the width `used` and the one `wanted` (less may leave a ridge), the room `lacking` (widen the part by that) and the `features` in it that stay off their place. `--feather` sets the width, in percent of BASE's diagonal.
- The sheet draws them grey; `held_vertices` and `blended_vertices` count them and the passage, and the quality numbers leave both out.

`--free ITEMS` names parts of BASE (ITEMS as above) that are not pulled to TARGET: they follow the surface around them. Pockets are found without it (see Limits); name what the wrap still crumples: an ear, a nostril, a part TARGET does not have. It stretches with them. `free_vertices` counts them, the quality numbers leave them out.

```bash
bmaya wrap body scan --in-place --free ear_faces -o check.png
```

A symmetric BASE on a symmetric TARGET comes out symmetric by itself. `--symmetry` changes left and right as one on any TARGET. BASE (to within a quarter of an edge) and the masks must be symmetric about BASE's own X axis, and a set point with a side (`wrist_l`) needs its twin set (`--points --mirror`, then `--accept`), or the command fails and says what is not.

```bash
bmaya wrap body scan --symmetry --keep shape --name scan_sym -o check.png
```

A TARGET sculpted from BASE itself goes with `--morph`: what already lies on TARGET stays where it is and only the changed spots move, so the rest of the body does not slide along its own surface. TARGET may be a piece of the model: past its cut edge BASE stays as it is, and `held_vertices` counts what stayed. An eye the sculpt has shut goes shut on BASE too. A set point or a line that lands elsewhere takes the skin around it along, out to four times its own move.

## Limits

- An open border of BASE (a neck cut, a sleeve, a hem) goes onto the border of TARGET that matches it in place, length and the way the surface ends there. A border without a match stays where the surface around it puts it. Two borders of BASE at one place, a seam not merged, stay together (`tied_vertices`) unless TARGET is open there.
- BASE and TARGET should be in about the same pose, or have points where they differ.
- Pockets of BASE (mouth bag, eye sockets) are found by themselves and follow their neighbours instead of being pulled; so do the lids of an eye hole that TARGET does not have. `free_vertices` counts them.
- Small separate parts beside the skin (eyeballs, brows, teeth, a tongue) are not pulled to it. When TARGET has the same part near the same place, each goes onto its own; otherwise it rides with the skin around it and keeps its shape, and `riding` names it: `vertices`, `centre`, one `vertex` of it. A separate hand or a mesh made of locks is wrapped as usual. To pull one of these parts anyway, put a point on it.
- BASE is one mesh. Combine parts first (in a copy), or wrap them one by one.
