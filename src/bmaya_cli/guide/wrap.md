# Wrapping one mesh onto another

`bmaya wrap BASE TARGET` bends BASE onto the surface of TARGET, as ZWrap or Wrap3 do: BASE keeps its vertex order, UVs and topology, TARGET can be anything (a scan, a dense triangle soup from a generator, another artist's body).

## Install

`bmaya install` brings scipy, the one package `bmaya wrap` needs.

## The loop

```bash
bmaya wrap body tripo_heavy -o check.png        # wrap, report, sheet
# open check.png; read `quality`, `problems`, `hint`
bmaya undo                                       # not right: take it back
bmaya wrap body tripo_heavy --keep shape --name heavy   # right: store it as a blend shape target
```

1. TARGET is placed first, BASE never moves. TARGET is turned upright, sized to BASE's height (times `--scale`), stood on BASE's floor and slid onto it. `fit` in the result gives the scale, rotation and offset used. A body that should be taller or shorter than BASE: `--scale 1.1`. A TARGET that already stands where it should (made from BASE, a scan aligned in Maya): `--in-place`.
2. When front and back fit about as well, `fit.ambiguous_facing` is true and `hint` says so: look at the sheet, and if BASE faces the wrong way, run again with `--flip`.
3. The result is a new mesh named `TARGET_wrap` unless `--name` gives another (`--keep mesh`, the default), a target on BASE's blend shape in front of its skin (`--keep shape`; the target's name takes letters, digits and _), or numbers only (`--keep none`). Each run is one undo step.

## Reading the result

Distances are in percent of BASE's bounding box diagonal, so the numbers mean the same at any scene scale (on a 183 cm body 1% is about 2 cm).

- `quality.distance_p95`, `distance_max`: how far BASE's vertices stayed from TARGET. Under 0.2% is on the surface.
- `quality.uncovered`: the share of TARGET's surface, in percent, that BASE does not reach (farther than 1%). BASE can lie on TARGET everywhere and still slide around a bulge, leaving it bare: the distances stay small and only this grows. Above 2% it is a problem, `uncovered`, at the BASE vertices nearest the bare spot. Mark points there; for a part that grew, see below.
- `quality.flipped`: faces turned inside out, compared with the way TARGET faces there: the underside of a big belly is not counted. A few at fingertips and toes are common; dozens mean a bad fit.
- `quality.stretch_max`: the longest edge growth, as a ratio. Above 5 shows torn spots.
- `problems`: up to five patches per kind, each with `kind`, the `centre` in BASE's object space, the worst value and a few vertex ids. `ok` is true when there are none.

`-o FILE` draws BASE wrapped, each vertex coloured from blue (on TARGET) to red (1% away or more); a red dot with a number marks each patch of `problems`, in that order, and shows through the mesh; the legend names the kinds. `--views front,right,back` is the default; `--size` sets the sheet's longest side. `-o` goes with `--keep mesh` or `--keep shape`; with `--keep shape` the sheet shows BASE with the new target at full weight. Look at the hands, feet and face: a wrong fit hides there first.

## Points

Points pin the wrap where BASE and TARGET differ in pose: arms lower, fingers curled. A point is a spot on BASE and where it lands on TARGET. Both are kept on the meshes in the scene, so the next `bmaya wrap BASE TARGET` uses them. Only `set` points pin the wrap.

```bash
bmaya wrap body tripo --points --show overview -o o.png                 # both meshes, grids 0-1
bmaya wrap body tripo --add wrist_l=front:0.91,0.42 --add elbow_l=front:0.78,0.27 --mirror -o p.png
# p.png: per point, a crop of BASE beside a crop of TARGET; read `points`, `to_check`, `hint`
bmaya wrap body tripo --set elbow_r=crop:0.45,0.55 --accept all -o p.png
bmaya wrap body tripo -o check.png                                       # wrap with them
```

- A SPEC is `VIEW:U,V` read off the overview (`front`, `back`, `left`, `right`, `top`, `bottom`; U left to right, V top to bottom), `crop:U,V` inside that point's crop on the pairs sheet, `vtx:ID` (a vertex of BASE for `--add`, of TARGET as numbered in the scene for `--set`), or `X,Y,Z` in BASE's object space. A ray that passes just beside a thin part moves onto it, and `notes` says so; a ray that misses fails with a hint.
- `--add` puts a point on BASE; moving one drops its landing. Each missing landing is proposed by a wrap pinned by the set points, with a `confidence` from 0 to 1; under 0.6 it is in `to_check` and drawn red. `--set` places a landing yourself, `--accept A,B` (or `all`) keeps proposals of an earlier call, `--propose` proposes every unset one again, `--remove` deletes points.
- `--mirror` adds the twin of each point named `_l`/`_r` (or `left`/`right`) across BASE's X.
- The pairs sheet draws 8 pairs, doubtful ones first; `--only a,b` picks them, `not_drawn` counts the rest.
- Points cost time: a proposal is a full wrap.

## Masks

Change one part of BASE and hold the rest, as for a chest or a face morph:

```bash
bmaya exec <<'PY'
cmds.sets("body.f[120:340]", name="chest")      # the faces that may change
PY
bmaya wrap body bust --in-place --region chest --keep shape --name bust -o check.png
```

- `--region ITEMS`: only these change. `--hold ITEMS`: these stay. ITEMS are vertices, edges or faces of BASE, a set of them, or the mesh. For more, put commas between them or repeat the option: `--hold "body.f[1:5],body.f[8:9]"`, in quotes because of the brackets. An index the mesh does not have is refused.
- Held vertices come back exactly. The change fades in over `--feather` percent of BASE's diagonal along the surface (default 3, about 6 cm on a body), on a smooth curve, so there is no crease at either end of the band.
- The sheet draws held vertices grey; `held_vertices` and `blended_vertices` count them. The quality numbers leave both out.

`--free ITEMS` names parts of BASE (ITEMS as above) that are not pulled to TARGET: they follow the surface around them, so TARGET's own detail there (a dent, a closed mouth, noise) is not pressed into them. Pockets are found without it (see Limits); name what the wrap still crumples: an ear, a nostril, a part TARGET does not have. A free part is not rigid: where its surroundings change proportions, it stretches with them. `free_vertices` counts free vertices, the quality numbers leave them out, and the sheet still colours them by distance, so red there is expected.

```bash
bmaya wrap body scan --in-place --free ear_faces -o check.png
```

`--symmetry` changes left and right as one, so a symmetric BASE gives a symmetric result. BASE (to within a quarter of an edge) and the masks must be symmetric about BASE's own X axis, and a set point with a side (`wrist_l`) needs its twin set (`--points --mirror` proposes the twins and `--accept` keeps them), or the command fails, says what is not and changes nothing; for BASE it lists the vertices without a twin.

```bash
bmaya wrap body scan --symmetry --keep shape --name scan_sym -o check.png
```

A TARGET sculpted from BASE itself (a morph, a blend shape taken out, BASE with a bigger belly) goes with `--morph`: what already lies on TARGET stays where it is and only the changed spots move, so the rest of the body does not slide along its own surface. No region to paint. Set points turn it off, since they say the skin moves; a part laid evenly (below) takes both.

```bash
bmaya wrap body body_fat --in-place --morph --keep shape --name fat -o check.png
```

## A part with a big new volume

Following closest points leaves a big belly, chest or hump bare: BASE's vertices stop at its foot. So with `--morph`, `--region` or `--hold`, a part whose area grows 1.25 times or more is laid another way: that part of BASE and the matching piece of TARGET are flattened onto one map, and the vertices spread over it. They stay on the surface, rings around the top stay rings, and it takes seconds.

```bash
bmaya wrap body belly_big --in-place --morph --keep shape --name belly -o check.png     # the change is found
bmaya wrap body bust --in-place --region chest --keep shape --name bust -o check.png    # you name it
```

- Every changed part is judged on its own: the belly is laid evenly, a slightly fuller cheek next to it goes to closest points. Skin a hair off TARGET, because TARGET's triangles run otherwise, only settles on it.
- `layout` in the reply: `method` (`even` or `nearest`), for `even` also `parts`, `vertices` and `growth` (the largest growth in area). When a part did not suit, `not_even` says why and `advice` what to do.
- A part suits when it has one outline, lies on TARGET along that outline, and is neither a whole closed piece nor a ring around a limb. `--layout even` insists: it fails with the reason instead of falling back. `--layout nearest` always follows closest points.
- Set points inside the part land exactly and bring the skin around them along: a nipple or a navel goes where you put it. Without points the top of BASE's part goes about to the middle of the volume, not to its tip.
- The mesh stretches as much as the skin grows: a chest 5 times larger has quads about twice as long. Add loops to BASE first if that is too coarse: with a few vertices between two set points a deep fold between them stays bridged.
- On a symmetric BASE pass `--symmetry`: both sides come out alike, and the part is found alike on both.
- `--preset` changes nothing here.

## Presets

`--preset fast` for a quick look, `normal` (default), `fine` for dense bases and small detail. A 2,100-vertex body onto a 300,000-triangle target takes about 25 seconds with `normal`, placing included; several times longer while other programs keep the processor busy.

## Limits

- BASE and TARGET should be in about the same pose, or have points on the elbows, wrists and fingertips where they differ.
- Pockets of BASE (mouth bag, eye sockets) are found by themselves and follow their neighbours instead of being pulled; `free_vertices` counts them.
- BASE is one mesh. Combine parts first (in a copy), or wrap them one by one.
- Clothes, hair and props on TARGET are wrapped onto like skin: remove them from TARGET first.
