# Wrapping one mesh onto another

`bmaya wrap BASE TARGET` bends BASE onto the surface of TARGET, as ZWrap or Wrap3 do: BASE keeps its vertex order, UVs and topology, TARGET can be anything (a scan, a dense triangle soup from a generator, another artist's body).

## Install

`bmaya install` brings scipy, the one package that `bmaya wrap` (and `skin --bind`, `--fix`, `--fold`) needs.

## Which job is it

Find yours, run the command, open the sheet. Do not write a solver, a projection or a shrink-wrap of your own: when the first try is not right, the reply says what to change (`fixes`).

**A body onto a scan or a generated body**

```bash
bmaya wrap body scan -o check.png
bmaya wrap body scan --add body --add hands -o pairs.png    # arms or fingers in another pose: find the points,
bmaya wrap body scan --accept all -o pairs.png              # keep the ones that are right, then wrap again
```

Look at the hands, the armpits and the face. Clothes and hair on the scan are skin to the wrap: delete them first.

**A head onto a head**

```bash
bmaya wrap head other_head -o check.png --views front,right
```

Eyes, teeth and brows ride along by themselves. TARGET without the neck BASE has: `--hold` the faces of the neck, and it still fits its body. A mouth or lids that are open on one mesh and shut on the other need a line along each lip or lid:

```bash
bmaya wrap head other_head --add face -o pairs.png            # nose, chin, ears, eyes, lips and their lines
bmaya wrap head other_head --accept all                       # after a look, the red pairs first
bmaya wrap head other_head -o check.png                      # wrap with them
```

`unseen` names the places TARGET has no opening for: set those by hand on the pairs sheet, or remove them.

**A blend shape from a sculpt of the same model** (a fatter body, a face morph with other topology, a chest or a belly sculpted as a piece without the rest of the body)

```bash
bmaya wrap body body_fat --in-place --morph --keep shape --name fat -o check.png
```

**A bigger belly, chest or bottom from another mesh**

```bash
bmaya wrap body bust --in-place --region chest --keep shape --name bust -o check.png
```

`chest` is a set of faces of BASE that may change, wider than the new volume by a few loops. When the edge of the piece lies on BASE, no set is needed: use the command above, `--morph` finds the place.

**A hand onto a hand**

```bash
bmaya wrap hand scan_hand -o check.png
```

The fingertips are found by themselves; `found` names them. A finger in the wrong place: `--add hands -o pairs.png`, move the pair, wrap again.

**A head, a hand or a foot onto a whole figure**

```bash
bmaya wrap hand scan -o check.png
bmaya wrap hand scan --onto "scan.f[2000:5200]" -o check.png    # you know where: faces of TARGET, or a set of them
```

BASE finds its place, turn and size by its shape; `fit.how` says `part`. A left hand goes onto the left hand of the figure; for the right one wrap a mirrored copy (`bmaya mirror hand --name hand_r`). When it fits several places alike, `fit.candidates` lists them and `hint` says how to choose. Something as small as an ear is seldom found on a whole head, and `fit.candidates` then lists places that are all wrong: name the faces around it with `--onto`, or set one point there.

**Clothes or hair onto another shape of the same thing** (a skirt onto a sculpted skirt, a hair cap onto a hair lump)

```bash
bmaya wrap skirt sculpted_skirt --in-place -o check.png
```

Hems go onto hems, thin cloth keeps both sides. Folds or locks finer than the polygons of BASE do not fit, `coarse` says so: subdivide BASE first. To make clothes follow a body that changed, use `bmaya transfer`, not a wrap.

**A rough cage onto a sculpt** (retopology: you give the loops, the wrap gives the surface)

```bash
bmaya wrap cage sculpt --in-place --on-target --symmetry --name low -o check.png
```

Build the cage in `exec` within a few centimetres of the surface, symmetric about its X axis for `--symmetry`. What the sculpt has and the cage has no polygons for does not appear: add loops there.

**The result has to stand where TARGET stands** (to carry its colors or textures over): add `--on-target`.

## The loop

```bash
bmaya wrap body tripo_heavy -o check.png        # wrap, report, sheet
# open check.png; read `quality`, `problems`, `fixes`, `hint`
bmaya undo                                       # not right: take it back
bmaya wrap body tripo_heavy --keep shape --name heavy   # right: store it as a blend shape target
```

1. TARGET is placed first, BASE never moves. TARGET is turned upright, sized to BASE's height (times `--scale`), stood on BASE's floor and slid onto it. `fit` in the result gives the scale, rotation and offset used. A body that should be taller or shorter than BASE: `--scale 1.1`. A TARGET that already stands where it should (made from BASE, a scan aligned in Maya): `--in-place`.
2. When front and back fit about as well, `fit.ambiguous_facing` is true and `hint` says so: look at the sheet, and if BASE faces the wrong way, run again with `--flip`.
3. A BASE that is a part of a model (a head, a hand, a foot, a sleeve) finds its own place instead: its turn, its size and where it lies on TARGET, which may be the same part alone or a whole figure. Nothing asks for it: an open border of BASE where it was cut off its model, with no border of TARGET to meet it, says it is a part. `fit.how` tells how TARGET was placed: `standing` (the height and floor rule of step 1), `part`, `points` (three or more set points that span BASE place a part by themselves) or `given` (`--in-place`). `fit.misfit` is how far the two are off each other as placed, 0 to 1, and `fit.clear` how many times worse the next best place fits. With a part, `--scale` makes TARGET bigger about the middle of BASE.
4. `--onto ITEMS` names the part of TARGET to wrap onto: faces, vertices, a set of them, as for `--region`. The rest of TARGET takes no part in the placing, in the wrap or in the numbers. Use it when you know where the part is: it is faster and cannot land elsewhere.
5. When BASE fits several places about alike (a hand on a figure with two hands alike, two heads), `fit.candidates` lists them, the one taken first: `centre` in world space, `vertex` (the nearest vertex of TARGET), `scale`, `misfit`. The hint says so. Look at the sheet; if it is the wrong one, name the right part with `--onto`, or set one point there (`--add NAME=...`, `--set NAME=vtx:ID`): a place that a set point does not agree with is left out. A mirrored fit is never taken: a left hand goes onto the left hand.
6. The result is a new mesh named `TARGET_wrap` unless `--name` gives another (`--keep mesh`, the default), a target on BASE's blend shape in front of its skin (`--keep shape`; the target's name takes letters, digits and _), or numbers only (`--keep none`). Each run is one undo step.
7. The new mesh stands at BASE, in BASE's size: TARGET was moved to BASE for the wrap and is still where it was in the scene (`target_moved`). `--on-target` puts the new mesh onto TARGET instead. Only its transform differs: its points stay in BASE's frame, so it still fits BASE as a blend shape.

## Reading the result

Distances are in percent of BASE's bounding box diagonal, so the numbers mean the same at any scene scale (on a 183 cm body 1% is about 2 cm).

- `quality.distance_p95`, `distance_max`: how far BASE's vertices stayed from TARGET. Under 0.2% is on the surface.
- `quality.uncovered`: the share of TARGET's surface, in percent, that BASE does not reach (farther than 1%). BASE can lie on TARGET everywhere and still leave a part of it bare: a finger it did not enter, a prop. For a part of a model on a bigger TARGET (a hand on a whole figure) only the part's own piece of TARGET counts. The distances stay small and only this grows. Above 2% it is a problem, `uncovered`, at the BASE vertices nearest the bare spot. Set points there.
- `edge` in `problems`: an open edge of BASE (a hem, a lip, a lid) lies on TARGET but more than 1% beside the edge of TARGET it belongs to. A line along it leads it there (see Points).
- `quality.flipped`: faces turned inside out, compared with the way TARGET faces there: the underside of a big belly is not counted. A few in a deep crease (an armpit, under a big chest) are common; dozens mean a bad fit. More of them than in the run before is a step back, whatever else got better: `bmaya undo`, take out the last points, and add them one or two at a time.
- `quality.shear_p95`, `shear_p99`: how many times longer one way than the other the worst 5% and 1% of the faces became, against their shape on BASE. 1 is untouched; above 3 for one face in a hundred is a problem, `skewed`.
- `quality.jump_p95`: how many times a face differs in size from its neighbor, again against BASE. Above 1.3 the mesh reads as patches: `uneven`.
- `quality.bend_p95` (degrees a face is bent out of its plane more than on BASE) and `growth_p99` (how many times longer the most grown faces are) describe the result; neither is a problem by itself.
- `problems`: up to five patches per kind, each with `kind`, the `centre` in BASE's object space, the worst vertex and a few vertex ids. `ok` is true when there are none.
- `fixes`: what to do about each kind of problem, the one that causes the others first: a command, or that points will not help and what will.

`-o FILE` draws BASE wrapped, with its edges. Where the faces kept their shape it is light grey; they turn yellow and then red as they get skewed or unlike their neighbors in size, and purple where BASE is off TARGET (full at 1%). The second row is the same close up: the part that changed when the rest stayed, else the worst spot; `close_up` in the reply says which. A red dot with a number marks each patch of `problems`, in that order, and shows through the mesh; the legend names the kinds. `--views front,right,back` is the default; `--size` sets the sheet's longest side. `-o` goes with `--keep mesh` or `--keep shape`; with `--keep shape` the sheet shows BASE with the new target at full weight. Look at the hands, feet and face: a wrong fit hides there first.

## Points

When BASE and TARGET are each a hand alone, a wrap with no set points finds the fingers on both meshes by itself and is led by the fingertips and the skin between the fingers it is sure of; `found` in the reply names them, `fused` the fingers TARGET has grown together. A body is not led this way: its ends lie where the nearest skin is the right one already, and it did not get better on any body tried. A face is led, alone or on its body, when both meshes show one: by the places both show and the wrap is sure of (nose, chin, ears, corners of eyes and mouth, lids, lips), and `found` names them. Where both faces have an opening in the same state, both eyes open or both mouths shut, the lids and lips of BASE are laid rim on rim onto TARGET's, free to slide along it, and `found` names those rows too (`lid_upper_l`, `lip_lower`). An opening only one face shows, or one open and one shut, is left as the nearest skin puts it, and so is a lid whose row of edges does not run from corner to corner; set points there (`--add face`). With `--morph`, or once a point is set, nothing is found by itself.

Points pin the wrap where BASE and TARGET differ in pose: arms lower, fingers curled. A point is a spot on BASE and where it lands on TARGET. Both are kept on the two meshes in the scene (an attribute `mwrapPoints`), so the next `bmaya wrap BASE TARGET` uses them. Only `set` points pin the wrap.

```bash
bmaya wrap body tripo --points --show overview -o o.png                 # both meshes, grids 0-1
bmaya wrap body tripo --add wrist_l=front:0.91,0.42 --add elbow_l=front:0.78,0.27 --mirror -o p.png
# p.png: per point, a crop of BASE beside a crop of TARGET; read `points`, `to_check`, `hint`
bmaya wrap body tripo --set elbow_r=crop:0.45,0.55 --accept all -o p.png
bmaya wrap body tripo -o check.png                                       # wrap with them
```

- A SPEC is `VIEW:U,V` read off the overview (`front`, `back`, `left`, `right`, `top`, `bottom`; U left to right, V top to bottom), `crop:U,V` inside that point's crop on the pairs sheet, `vtx:ID` (a vertex of BASE for `--add`, of TARGET as numbered in the scene for `--set`), or `X,Y,Z` in BASE's object space. A ray that passes just beside a thin part moves onto it, and `notes` says so; a ray that misses fails with a hint.
- `--add body` and `--add hands` find the points themselves, from the shape, with no world axes: `crown`, and with `_l` and `_r` `wrist`, `elbow`, `shoulder`, `hip`, `knee`, `ankle`, `heel`, `toe`; per hand `thumb_tip`, `index_tip`, `middle_tip`, `ring_tip`, `little_tip`, the skin between two fingers as `thumb_web`, `index_web`, `middle_web`, `ring_web` (named by the finger on the thumb's side), and `wrist_thumb`, `wrist_little`. BASE may be a hand alone: its points have no side and go onto the nearest hand of TARGET. The same places are found on TARGET, and the skin around each fingertip of BASE is laid on TARGET's to say where its vertex lands. The fingertips, the skin between the fingers and the crown are sure; a ring around a limb with nothing sharp on it (wrist, elbow, shoulder, knee, ankle, hip) and the broad ends of a foot (toe, heel) always come in `to_check`. A name that is taken keeps its point. The sheet starts with all pairs of one side on BASE and on TARGET, names beside them: a finger that got another finger's name shows there.
- `--add face` does the same for a face, whichever way the head is turned, alone or on a body: `nose_tip`, `nose_root`, `chin`, with `_l` and `_r` `ear_top`, `ear_lobe`, and where the mesh has the opening `eye_inner`, `eye_outer`, `lid_top`, `lid_bottom`, `mouth` (a corner), `lip_top`, `lip_bottom`. The lines `lid_upper_l`, `lid_lower_l`, `lid_upper_r`, `lid_lower_r`, `lip_upper`, `lip_lower` come with them and work once their points are set.
  - An opening is a hole in the skin, a pocket behind the lids or lips, or an eyeball or teeth that show between them. An eye sculpted into the skin and a mouth shut without a slit have none and are not named.
  - `unseen` lists the places BASE has and TARGET does not show: `--set` one by hand or `--remove` it with its line.
  - In `to_check` always: the root of the nose, a pair that lies at different spots of the two faces, an opening that is open on one and shut on the other.
- A TARGET whose fingers are grown together (a mitten, a rough scan) gets no landings for them: `fused` names the fingers, and a wrap leaves the sides between these fingers in BASE's shape instead of tearing them over the lump.
- The points stay on BASE. With the next TARGET, `bmaya wrap BASE OTHER --points` finds the landings of these names on it by shape; a point you moved by hand is proposed by a wrap, like any other.
- `--add` puts a point on BASE; moving one drops its landing. Each missing landing is proposed by a wrap pinned by the set points, with a `confidence` from 0 to 1; under 0.6 it is in `to_check` and drawn red. `--set` places a landing yourself, `--accept A,B` (or `all`) keeps proposals of an earlier call, `--propose` proposes every unset one again, `--remove` deletes points.
- `--mirror` adds the twin of each point named `_l`/`_r` (or `left`/`right`) across BASE's X.
- The pairs sheet draws 8 pairs, doubtful ones first; `--only a,b` picks them, `not_drawn` counts the rest.
- Points cost time: a proposal is a full wrap.

A mouth that opens or a lid that closes needs a whole row of edges in place: next to the lower lip of a shut mouth lies the upper lip, so a wrap alone never opens it. A line does it:

```bash
bmaya wrap head scan --add corner_l=vtx:809 --add low_l=vtx:264 --add low=vtx:266 --mirror -o p.png
bmaya wrap head scan --set low=crop:0.5,0.8 --accept corner_l,corner_r,low_l,low_r -o p.png
bmaya wrap head scan --line lower_lip=corner_r,low_r,low,low_l,corner_l -o lines.png --only lower_lip
```

- `--line NAME=A,B,C` goes along the edges of BASE, the shortest way from each point to the next, along an open border when there is one. The points move onto vertices. On TARGET the line is the smooth curve through their landings, laid on the surface; the vertices between two points keep their spacing from BASE. The same point first and last closes it.
- The sheet draws each line on both meshes, a dot per vertex. When it leaves the row you meant, put one more point on it. Three to five points are enough for a lip or a lid; draw the upper and the lower one apart, from corner to corner.
- A line works once all its points are set; `lines` lists each with its `edges`, `state` and `waits_for`. `--remove NAME` deletes a line and leaves its points. Lines stay on BASE, so the next TARGET needs only the landings.
- `bmaya topo BASE --ids` lists the vertices of the closed loops of BASE.

## Masks

Change one part of BASE and hold the rest, as for a chest or a face morph:

```bash
bmaya exec <<'PY'
cmds.sets("body.f[120:340]", name="chest")      # the faces that may change
PY
bmaya wrap body bust --in-place --region chest --keep shape --name bust -o check.png
```

- `--region ITEMS`: only these change. `--hold ITEMS`: these stay. ITEMS are vertices, edges or faces of BASE, a set of them, or the mesh. For more, put commas between them or repeat the option: `--hold "body.f[1:5],body.f[8:9]"`, in quotes because of the brackets. An index the mesh does not have is refused.
- Held vertices come back exactly. The free part lies on TARGET up to the border of the held part. Where TARGET runs off that border by more than half an edge of BASE, the step is spread over `--feather` percent of BASE's diagonal along the surface (default 3, about 6 cm on a body).
- The sheet draws held vertices dark grey; `held_vertices` and `blended_vertices` count them. The quality numbers leave both out.

`--free ITEMS` names parts of BASE (ITEMS as above) that are not pulled to TARGET: they follow the surface around them, so TARGET's own detail there (a dent, a closed mouth, noise) is not pressed into them. Pockets are found without it (see Limits); name what the wrap still crumples: an ear, a nostril, a part TARGET does not have. A free part is not rigid: where its surroundings change proportions, it stretches with them. `free_vertices` counts free vertices, and the quality numbers leave them out.

```bash
bmaya wrap body scan --in-place --free ear_faces -o check.png
```

A symmetric BASE on a symmetric TARGET comes out symmetric by itself, with points too when each has its twin and lands alike. `--symmetry` changes left and right as one on any TARGET. BASE (to within a quarter of an edge) and the masks must be symmetric about BASE's own X axis, and a set point with a side (`wrist_l`) needs its twin set (`--points --mirror` proposes the twins and `--accept` keeps them), or the command fails, says what is not and changes nothing; for BASE it lists the vertices without a twin.

```bash
bmaya wrap body scan --symmetry --keep shape --name scan_sym -o check.png
```

A TARGET sculpted from BASE itself (a morph, a blend shape taken out, BASE with a bigger belly) goes with `--morph`: what already lies on TARGET stays where it is and only the changed spots move, so the rest of the body does not slide along its own surface. No region to paint. TARGET may be a piece of the model: past its cut edge BASE stays as it is, and `held_vertices` counts what stayed. A set point or a line that lands elsewhere takes the skin around it along, less and less out to four times its own move; the rest still stays, and so do teeth and eyes that TARGET leaves in place.

```bash
bmaya wrap body body_fat --in-place --morph --keep shape --name fat -o check.png
```

## A part with a big new volume

A belly or a chest that grows needs no option of its own. The faces get bigger all over the new volume and stay as square as it allows; neighbors differ little in size, and the change fades into the skin around it.

```bash
bmaya wrap body belly_big --in-place --morph --keep shape --name belly -o check.png     # the change is found
bmaya wrap body bust --in-place --region chest --keep shape --name bust -o check.png    # you name it
```

- The mesh stretches as much as the skin grows: a chest 5 times larger has quads about twice as long. Add loops to BASE first if that is too coarse.
- Nothing on TARGET says how skin slides around a smooth ball. A nipple or a navel goes where you put it with a set point.

## Limits

- An open border of BASE (a neck cut, a sleeve, a hem) goes onto the border of TARGET that matches it in place, length and the way the surface ends there. A border without a match stays where the surface around it puts it.
- BASE and TARGET should be in about the same pose, or have points on the elbows, wrists and fingertips where they differ.
- Pockets of BASE (mouth bag, eye sockets) are found by themselves and follow their neighbours instead of being pulled; so do the lids of an eye hole that TARGET does not have. `free_vertices` counts them.
- Small separate parts beside the skin (eyeballs, brows, teeth, a tongue) are not pulled to it. When TARGET has the same part near the same place, each goes onto its own; otherwise it rides with the skin around it and keeps its shape, and `riding` names it: `vertices`, `centre`, one `vertex` of it. A separate hand or a mesh made of locks is wrapped as usual. To pull one of these parts anyway, put a point on it.
- BASE is one mesh. Combine parts first (in a copy), or wrap them one by one.
- Clothes, hair and props on TARGET are wrapped onto like skin: remove them from TARGET first.
