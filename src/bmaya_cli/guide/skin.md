# Skinning

Bind a body with `bmaya skin MESH --bind ROOT`, clothes with `--copy-from BODY` (clothes combined into one mesh with a whole body bind with it). Do not use `cmds.skinCluster` on its own to get weights: it gives each vertex to the closest bones, so a hand at the hip takes the hip along, and Maya's better binds (heat map, geodesic voxel) need a window. Never set weights with `skinPercent` vertex by vertex: it takes about 10 ms a vertex, and when the weights you give add up to a little less than 1 (rounded numbers do), Maya puts the rest on other joints.

- First `bmaya skin body --check hips`: what no weights mend, the worst first. Joints `outside` the body, in the `wrong finger` or `aside` of their limb come with the place `to` move them to (`next` has the command; it leaves the children where they are); bends with fewer than three edge `loops` come with the `edges` to cut; then two joints in `one place`, reversed `normals`, `sides` that differ. `-o joints.png` draws the worst place through the skin. It knows arms, legs, hands and the spine by name and build; `notes` says what it could not judge. It changes nothing, and `--bind` puts the worst of it into `issues` by itself.
- `bmaya skin body --bind hips` binds a mesh to the joints under `hips` as they stand now; pose them into the rest pose first. The weights spread through the inside of the body, not across the gap between an arm and the ribs, then get softened so that joints keep their volume when they bend. Open edges, several pieces and parts that cross are fine. One undo step, 5 to 20 s (a minute at 100,000 vertices), no window needed; it needs the scipy that `bmaya install` brings.
  - Read what it left out: `outside` are joints with no flesh around them (weapons, a skeleton that does not fit the mesh), `helpers` stand on another joint or along its bone (twist, roll), `ends` are tip markers. They get no weight. `idle` joints got none though they should: look at them. `unreached` vertices follow their neighbours.
  - `--skip weapon_r,eye_l` keeps joints that do stand inside the body from taking flesh. `--max 8` allows more influences per vertex (default 4).
  - On a skinned mesh it makes all weights anew at the bind pose; the pose and the keys stay. Leave ROOT out there to keep the joints the skin has. When the rig skins helpers instead of the arm itself, the helper that turns with the arm takes its flesh (`stand_ins`). `issues` names joints the skeleton runs through but the skin does not have.
  - Then measure with `bmaya skin body --bend` and look, as the `next` line of the reply says: bend arms, elbows, groin and knees far with `bmaya views body --style weights --joint thigh_l --with thigh_l.rx=-90 -o bent.png`. Good numbers do not show a torn armpit.
- `bmaya skin [NAME ...]` reports each mesh's skin: influences and how many vertices each moves, the most influences on one vertex, influences with no weight, whether the skeleton stands at the bind pose, and what a game engine trips on (over `--max` influences, default 4; weights not adding up to 1; unweighted vertices; dual quaternion; influences that are not joints). `sample` gives vertex numbers per issue; `--verts 0:20` prints those weights.
- `bmaya skin NAME --save w.json` writes a JSON list with one `{joint: weight}` object per vertex, in vertex order: `[{"hip": 0.7, "thigh_l": 0.3}, ...]`. `--load w.json` sets the weights from such a list in one undo step; `{"weights": {"12": {...}}}` sets only the vertices it names. A mesh with no skin is bound to the joints the file names. Write weights you compute yourself to such a file and load it.
- `--rename "{}_r"` (or `"rig:{}"`, or `arm=forearm_r`) maps the file's names to the scene's joints. Keep the quotes: PowerShell reads `{}` as code.
- `bmaya skin NEW --copy-from OLD` gives a remeshed or edited mesh the weights of the closest point on the old one, at the bind pose whatever pose the skeleton is in. `bmaya skin hand_l --copy-from hand_r --mirror x` skins a mirrored copy, pairing joints by name (hand_r/hand_l, L_hand, LeftHand). Alone, `--mirror +x` copies the +x half of one mesh onto its -x half.
- `--prune` drops weights under 0.01 (`--prune 0.05`), `--max 4` keeps the 4 biggest per vertex, `--normalize` makes rows add up to 1. They combine with each other and with the edits above. Every edit is one undo step.
- `bmaya views NAME --style weights --joint J -o w.png` draws one joint's weights, blue none to red all; `--style influence` gives each joint a color. Add `--with lo_r.rz=90` to see them on the bent mesh.
- `bmaya skin NAME --bend` checks how a body bends: it takes about 30 extreme poses by itself and puts the scene back. `worst` names each trouble (`thin`, `bulge`, `crease`, `tear`, `twist`) with its pose, vertices and the joints that pull them. Score 1 is usual for hand-made skins, 2 is twice as bad. Save before you edit weights, compare after: `--bend --save before.json`, then `--bend --against before.json` lists what got `better` and what `worse`. A joint in `joints.missing` is named by hand: `--role hand_l=joint15`.
- `bmaya skin NAME --fix shoulder_l:under --grow 6 --bones upperarm_l,clavicle_l,spine_03` mends one bad place: the armpit here, `hip_l:inner` is the groin, and `vtx:0:20,45`, `selection` or `near:JOINT:RADIUS` name any other. You decide which joints may pull it (without `--bones` it lists those round the zone); the command carries the weights in from the skin round the zone, so that skin must be good and the zone must cover all of the damage. `--grow` widens it: start with what `--bend` suggests in `next`, since a zone much wider than the damage spreads the bend. It never widens into the other leg: when both thighs are bad where they meet, name both, `hip_l:inner+hip_r:inner`. Read `poses.verdict`: it says outright when a pose got worse, then `bmaya undo` and do what `next` says. `--pin` keeps vertices as they are, `--mirror x` fixes the other side too. It does not mend a body whose whole binding is bad.
- `bmaya skin NAME --fold knee_l --width 1.2,0.8 --inside 0.6,0.6 --mirror x` sets the bend of a knee, elbow, wrist, ankle or finger: how far the passage from bone to bone reaches up and down, in radii of the limb. Without numbers it tells the passage of now as options (`now.set`; `off` over 0.05 means it is only near them). Start with `--width 1,1`. Thin or bulging: narrower. Sharp crease or tear: wider. `--inside` is the side that folds in, `--shift 0.3` moves the middle down the limb. Only the two bones change: twist joints go with their bone, half-turn joints and the rest stay (`kept`). Use it when the place is held by the right joints and bends badly, `--fix` when wrong joints hold it.
- After an edit of the rig compare the skin of the two scenes, not the joints: joints can match to the last digit while the skin has slid, when a helper joint hangs under another parent. `bmaya diff --clip walk,run --save before.npz` in the scene before the edit (`--frames 0:30` or `--row "leg_l_ctrl.ty=40"`, repeated, for other poses), then `bmaya diff --against before.npz -o worst.png` in the scene after it. It pairs the meshes by name and `worst` gives the mesh, the pose, the distance, the vertex, the joint that moves it (`near`) and that joint's `parent` when it changed.
- `bmaya audit` lists the same skin issues, and `bmaya export` reports them before writing.
- `bmaya skin MESH --rebind` makes the current pose the bind pose (`bmaya guide bones`).

## Blend shapes on other meshes

`bmaya transfer body shirt [--targets A,B] [--follow]` carries every target of the body's blend shape to a mesh of any topology (clothes, a retopology, added loops), sampled by closest point. `--follow` makes the shirt's weights follow the body's. Use it instead of rebuilding targets by hand.

## Recipe

```python
# a chain of joints
cmds.select(clear=True)  # otherwise the new joint parents under the selection
joints = [cmds.joint(name=n, position=p) for n, p in
          [("spine_01", (0, 0, 0)), ("spine_02", (0, 50, 0)), ("spine_03", (0, 100, 0))]]
cmds.joint(joints[0], edit=True, orientJoint="xyz", secondaryAxisOrient="yup",
           children=True, zeroScaleOrient=True)
# freeze the mesh and delete its history before binding
```

```bash
bmaya skin body --bind spine_01
```
