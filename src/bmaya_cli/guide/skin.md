# Skinning

What a good skin is, in this order:

1. **Every patch goes with its own bones.** The ribs not with the arm, one thigh not with the other. That is the work of weights.
2. **A bend keeps its volume.** Weights alone cannot do it: the best ones leave a bent elbow or knee 60 to 90 % of it. Half joints bring it to 70 to 97, a shape for the pose to 87 to 100. Good rigs are built of all three, in this order: weights, joints, shapes.
3. **Skin may go into itself where it folds.** Inside an elbow, a knee, a fist, an armpit or a groin flesh presses on flesh; in a mesh it passes through. That is normal and nobody sees it. Never make a limb thinner to get rid of it, and do not count crossing faces there. What is a fault: a hand in the hip, one thigh in the other, a fingertip through the palm. `bmaya audit body --inside --with index_01_l.rz=80` tells those, and only counts the folds of bends (`folds`).

"Skin this body" is these steps in this order. Each ends with a look; one that finds nothing costs one call.

1. **Check the mesh and the skeleton.** `bmaya diff body --mark` first, for step 8. `bmaya skin body --check hips -o joints.png`: joints outside or beside their limb, too few edge loops at a bend, reversed faces. `--check hips --mend` moves all those joints to their places; for the rest `next` has the command. No weights make up for a joint in the wrong place, and `--bend` does not see it.
2. **Bind** in the rest pose: `bmaya skin body --bind hips`. Not `cmds.skinCluster`: it gives skin to the closest bone, so a hand at the hip takes the hip along. Then `bmaya skin body`: `stray` lists skin that follows a joint of another part of the body; run the `fix` of each row before `--bend`.
3. **Look at the extreme poses.** `bmaya skin body --bend --save before.json -o bends.png` takes about 30 poses and puts the scene back. Open the picture: the poses that hurt most, or, when nothing is over 1.5, the deepest ones. `--poses fist,leg_front` with `-o` draws the poses you name, up to 4: do not pose the joints yourself. Score 1 is usual for skins made by hand: up to 1.5 leave a place alone, 2 is seen in the game.
4. **Mend the worst place** over 1.5 with the `fix` of its row; a row with `also` is on both sides, add `--mirror x`. A `fix` with `--bind` gives the whole mesh new weights but for hand work, so take it first. Read `poses.verdict`: at WORSE, `bmaya undo` and take the next row. One place at a time, then `bmaya skin body --bend --against before.json -o bends.png` again. Stop when nothing is over 1.5. One side good and the other not: `--mirror +x --max 4` copies the good half. What is left after a pass over the rows is not the weights: steps 5 and 6.
5. **Helper joints** when the weights are done. Two questions. Do the hands turn over in the game (gestures, weapons, climbing)? Then `bmaya skin body --helpers wrist`, even when every score is fine: `--bend` rolls a hand by 80 degrees only, and past that a wrist without twist joints wrings thin like a cloth. Does an elbow, a knee or a rolled limb get thin? With weights alone it mostly does. `helpers` in the reply of `--bend` names the kinds; no such field: none is needed for the poses. All at once: `--helpers elbow,knee,twist`. Each is a joint more in the game, so ask first. Compare `bends.png` before and after: a better number can look worse; `--helpers off` takes them out.
6. **Shapes** for the volume and the form that are still wrong in one pose, last, when the weights and the joints are done: `bmaya skin body --shape elbow_l --mirror x` makes a blend shape that fills the limb again, comes in with the bend and is zero at rest; `hip_l=squat` or `knee_l=110` names the pose, else it takes the worst one. A refusal says what stands in the way: too few edge loops (step 1) or torn skin (step 4). Two for an elbow or a knee, at 90 and at 140 degrees: each helps mostly near its own. Look at it with `bmaya skin body --bend --poses elbow_140 -o bends.png`; `bmaya undo` takes it back. When weights or helpers change later, `bmaya skin body` calls it `stale`: the same call makes it anew.
7. **Clothes** when the body is done: `bmaya skin shirt --copy-from body`, then `bmaya skin shirt --bend --over body -o over.png`: where the body comes through, drawn in those poses. Clothes in one mesh with the whole body are bound with it.
8. **Hand over.** `bmaya diff body` against the mark of step 1 must say `moved: 0`: the shape at rest is as it was. `bmaya skin body` must have no `issues` (influences, sums, vertices without weight, skin on a joint of another part). Save the scene: the skin keeps its `steps` in it, and hand work is told apart later. Tell the user what is still over 1.5 and what they painted that you kept.

A skin that came to you goes the same way without step 2. Begin with `bmaya skin body`: `by_hand` says whether an artist painted it. `--mend` refuses joints that a mesh hangs on already, and says how to go on.

## By place

Joint names here are examples. The options go after `bmaya skin body`. `--fix` needs `--bones`: the joints of the place, twist joints too when there are any. Without it the command changes nothing and lists who holds the skin there.

| Place | Who holds it | Usual fault | What mends it |
|---|---|---|---|
| shoulder | clavicle and upper arm, half each over the joint | the arm holds the top alone: a dent or a step when it goes up | `--fix shoulder_l:over --bones clavicle_l,upperarm_l`, or `front`, `back` |
| armpit | clavicle and chest together more than the arm | a web or a spike from arm to ribs with the arm up | `--fix shoulder_l:under --bones upperarm_l,clavicle_l,spine_03` |
| elbow | its two bones, half each on the joint | thin when it folds: no weights keep it full | `--helpers elbow`, then `--shape elbow_l`; folded flat as paper, `--fold elbow_l --width 1,1` comes first |
| wrist | forearm and hand, no finger | a crease, skin wrung by a roll | `--fix wrist_l:inner --bones lowerarm_l,hand_l`, the side the reply names; thin: `--fold wrist_l --width 1,1`; wrung: `--helpers wrist` |
| hip, groin | pelvis two thirds in front and behind; between the legs both thighs alike | a sharp crease in front; a thigh pulls the belly or the other leg | `--fix hip_l:front --bones pelvis,thigh_l`; the inner sides `--fix hip_l:inner+hip_r:inner --bones pelvis,thigh_l,thigh_r`. A bulge `under` with the leg at the side: no `--fix` mends it, `--shape hip_l=leg_side` may, else leave it |
| knee | its two bones, half each on the joint | the other thigh pulls the inner side; thin when it folds | `--fix knee_l:inner --bones thigh_l,calf_l`; thin: as the elbow |
| foot | shin to the ankle, foot with the heel, toe from the ball on | a tear in front with the foot down: the passage is too narrow | `--fix ankle_l:front --bones calf_l,foot_l` |
| neck | the head alone above the jaw; at the base the chest with a little clavicle | the neck holds the skull: the nape swells with the head back | the `fix` of the reply (`vtx:... --bones head`); the base: `--fix neck:front --bones spine_03,neck_01` |
| fingers | each finger its own bones; the palm the hand | a neighbour pulls: the fist swells | the `fix` of the reply (`vtx:... --bones` its own) |
| trunk | spine and pelvis, nothing of an arm | an arm at rest beside it takes it along | `--bind` |

## Weights, a joint or a shape

| You see | It is | Do |
|---|---|---|
| skin moves with a bone that is not its own | weights | `--fix` with the right `--bones`; in many places at once `--bind` |
| a tear or a step between the two bones of a joint | weights, passage too narrow | `--fix PLACE:SIDE --bones` the two |
| a wrist or an ankle gets thin, an elbow or a knee folds flat as paper | weights, passage too wide | `--fold PLACE --width 1,1` |
| an elbow or a knee gets thin | a helper joint that takes half the bend | step 5 |
| it is still thin with it, or a deep bend creases | a shape for that pose | step 6 |
| skin goes into itself inside a bend | normal | nothing |
| the wrist, arm or thigh wrings when it rolls | twist joints | step 5 |
| hip or shoulder flat in one pose, a kneecap or a muscle of wrong form, two poses that want opposite weights | a shape for that pose | step 6 |
| the limb slides sideways in every pose | the joint | step 1 |

## What to know about the commands

- `--bind`: `outside` joints have no flesh round them, `helpers` stand on or along another joint, `ends` are tips, `face` are jaw, eye and brow joints (the skin stays with the head; a separate eyeball goes to its eye); these get no weight and that is right. Half and twist joints the rig already has get their skin by themselves (`helper_joints`). `idle` joints should have got some: look at them. `--skip weapon_r,eye_l` keeps joints inside the body from taking flesh, `--max 8` allows more influences than 4. On a skinned mesh it makes all weights anew but for hand work; leave ROOT out there.
- `--fix ZONE --bones A,B --grow 6`: you say which joints may pull, it carries the weights in from the skin round the zone. So that skin must be good and the zone must cover the damage, not much more. Zones are places, `vtx:0:20,45`, `selection`, `near:JOINT:RADIUS`, joined with `+`. `--mirror x` does the other side too, `--pin` keeps vertices. It gives no volume back: that is `--helpers` and `--shape`.
- `--fold knee_l --width 1.2,0.8`: how far the passage reaches up and down, in radii of the limb. Thin or bulging: narrower. Crease or tear: wider, which costs volume. `--inside` is the side that folds in, `--shift 0.3` moves the middle down. Without numbers it tells the passage of now.
- `--helpers`: `elbow` and `knee` take half of the bend and share the skin on its outer side; `twist` puts two joints along each forearm, upper arm and thigh, `wrist` only along the forearms; `elbow_l` or `wrist_r` is one side alone. `hip` and `shoulder` only when named: they gain little and can sharpen the crease, and they do not mend a groin that is bound badly. Orient the skeleton first. They follow by themselves, with controls, IK or keys: do not key them, an export bakes them. `--helpers off` gives the skin its weights back, but for what was painted since.
- `--copy-from body` on clothes takes the skin that is near and looks the same way, so a trouser leg takes none of the other leg; where the cloth stands off the weights go on along it. Buttons and buckles move as one: `hard` lists them, `--hard vtx:812,1040` names them by a vertex each, `--hard none`, `--hard all` for armour.
- `--bend --over body`: `worst` has the place, pose, depth and vertices of both meshes. What is through `at_rest` push out first. Then `next` says whether the cloth lies too close or its weights are off. Skin that clothes always cover is best deleted in the game copy of the body.
- `--bend`: `n` in `worst` is the number on the picture. A joint in `joints.missing` is named by hand: `--role hand_l=joint15`. `within_usual` counts changes that do not matter.
- Hand work stays. Weights changed since bmaya's last edit, by a brush or your own `exec`, are held by `--bind`, `--fix`, `--fold` and `--helpers` (`by_hand`). Tell the artist; `--free ZONE` or `--free all` only at their word. With `by_hand: null` bmaya cannot tell, and `--bind` replaces everything: ask first or keep a copy with `--save`. `--load`, `--copy-from` and `--mirror` always replace.
- The mesh was changed: `bmaya skin NEW --replay OLD` gives an unskinned NEW at the same place the steps and the hand work of OLD. OLD was not bound by bmaya: `--copy-from OLD`. The skeleton was changed: `--rebind --keep-shape`, then `bmaya skin body --replay`.
- The other side: `--mirror +x` copies one half of a mesh onto the other; `bmaya skin hand_l --copy-from hand_r --mirror x` a mirrored copy.
- Weights of your own: `--save w.json` and `--load w.json`, a list of `{"hip": 0.7, "thigh_l": 0.3}` per vertex, or `{"weights": {"12": {...}}}` for some; `--rename "{}_r"` maps names. Never `skinPercent` in a loop: 10 ms a vertex, and sums under 1 go to other joints.
- One joint's weights as colors: `bmaya views body --style weights --joint J --with lo_r.rz=90 -o w.png`; every joint its color: `--style influence`.
- After an edit of the rig compare the skin, not the joints: `bmaya diff --clip walk,run --save before.npz` in the scene before it (or `--frames 0:30`, `--row "leg_l_ctrl.ty=40"`), `bmaya diff --against before.npz -o worst.png` after it.
- Blend shapes onto clothes or a new topology: `bmaya transfer body shirt [--targets A,B] [--follow]`; `--follow` makes the weights follow the body's. Needed for clothes over a body with `--shape`: weights alone let the filled limb come through them.
