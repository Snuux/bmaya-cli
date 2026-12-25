---
id: doc-4
title: 'Skinning: working order and test poses'
created_date: '2026-12-25T13:16:33Z'
labels:
  - skin
---
Web research, 25 December 2026. Keys like [LIDA] point to the list in "Skinning: sources". A line marked **not confirmed** has no source that could be opened, **inference** is the researcher's own conclusion.

## 2. The working order

1. **Check the mesh.** Loops at every bend, a modelled armpit, no inverted faces. If the loops are missing, stop and say so. Weights cannot replace them.
2. **Check the skeleton.** Joints inside the limbs. Shoulder above the elbow line. Hinges on one axis. Left and right equal: bone lengths within 1 % [DEEP]. No two skin joints in the same place, mirroring breaks there [FIG] [WIKI].
3. **Bind pose.** See 2.1.
4. **Key a test clip before painting** [FIG] [CAVE10]. See part 3.
5. **Block.** Every vertex 1.0 to one bone. Either start from the trunk outwards or from the toes inwards; both are taught [CAVE10]. Give all to the pelvis first, then hand it out, locking what is done [CAVE10]. For the agent: closest joint per region.
6. **Look at the blocks in the poses.** Wrong owners show best now. In one lesson the blocking itself cured a narrowing knee [AD-L].
7. **Smooth one joint at a time.** Two bones unlocked, 1–2 passes [CAVE10]. Cut masks before smoothing; a cut made after leaves a crease [LIDA].
8. **Trunk first, then hips and shoulders, then limbs, then hands.** With layers: trunk at the bottom, clavicle and arm above it with masks [ST].
9. **Mirror** after the blocks are right and again at the end [CAVE10].
10. **Helpers.** Twist joints, half-turn joints, then pectoral and deltoid. Weights for them must be made on purpose: automatic binding cannot separate a helper that stands on the same spot as its main joint [CAO].
11. **Repair by pose.** Worst pose first, then the ones between [MH-BODY]. One cause at a time, same pose again [SORC]. Measure the other poses too: fixing one shoulder pose breaks others [PC2].
12. **Prune, cap at 4, normalise.** Then test again. A coarse limit such as 0.01 left small steps on gentle surfaces in one case [LIDA].
13. **Clothes.** Copy weights from the finished body, same joints [CAVE10] [U2] [MH-BODY]. Then only fix what goes through. Straps and buckles rigid.
14. **Corrective shapes last.** See 2.2.
15. **Export, load again, test the loaded file.**

A cheap trick several people use: skin a low-poly "sock" of the body first, then copy the weights to the real mesh [FIG] [PLU].

### 2.1 A or T

- For skinning: arms down 45°, half way between hanging and raised, so each side stretches half as much [TPOSE]. One 2026 thread adds slightly bent legs [TA3].
- For the control rig and HumanIK: T [TPOSE] [TA3]. A usual answer is to bind in A and store the T as an offset [TA3].
- Agent skill for Blender: A at 30–45° [EL4].
- A character that lives with arms down (walk, idle, aim) gains from A. One that swings overhead gains less (inference).

### 2.2 When to stop painting

| Sign | Then |
|---|---|
| Wrong bone moves the area | weights |
| Limb gets thinner in a bend past about 90° | half-turn helper |
| Limb gets thinner in a roll | twist joints |
| Right volume, wrong form (biceps, kneecap, elbow point) | corrective shape or surface helper |
| Two poses need opposite weights at one vertex | helper or shape; no weight solves it (inference) |

- Fix joints and weights before the first shape [TA2]. Sculpt it in the extreme pose [TA2].
- How many: 1–2 per knee, about 4 per shoulder [TA2].
- Rough share: 80 % weights, 20 % shapes [CAVE10].
- Shapes move in straight lines, so big turns need in-between shapes [BRE]. Joints move in arcs. Epic gives the same reason for using joints first [MH-DNA].

---

## 3. Range of motion test

### 3.1 Degrees

AAOS = clinical chart [AAOS]. CDC = measured averages, age 20–44, women / men [CDC]. "Test" = the value I suggest for a clip, made from these and from the lists in 3.2.

| Joint | Move | AAOS | CDC | Test |
|---|---|---|---|---|
| Neck | nod / back | 45 / 45 | – | ±45 |
| | tilt | 45 | – | 40 |
| | turn | 60 | – | ±70 |
| Clavicle | up / down | – | – | +30 / −15 |
| | forward / back | – | – | +30 / −15 |
| Shoulder | forward | 180 | 172 / 169 | 90, 170 |
| | sideways | 180 | – | 90, 150–170 |
| | back | 60 | – | 45 |
| | across the chest | 40 | – | 40 |
| | roll out / in | 90 / 70 | – | ±70 |
| Elbow | bend | 150 | 150 / 145 | 90, 130, 145 |
| Forearm | palm down / up | 80 / 80 | 82 / 91, 77 / 85 | ±80 |
| Wrist | down / up | 80 / 70 | – | 70 / 60 |
| | to thumb / to little finger | 20 / 30 | – | 20 / 30 |
| Finger | root / middle / tip | 90 / 100 / 90 | – | fist: all |
| Thumb | root knuckle / tip | 50 / 80 | – | 50 / 80 |
| Spine | forward / back / side | 60 / 25 / 25 (search summary only) | – | 50 / 25 / 25 |
| Hip | forward | 120 | 134 / 130 | 90, 120 with the knee bent |
| | back | 30 | 18 / 17 | 20 |
| | sideways / in | 45 / 30 | – | 45, 65 / 25 |
| | roll | 45 / 45 | – | ±40 |
| Knee | bend | 135 | 142 / 138 | 90, 130 |
| Ankle | up / down | 20 / 50 | 14 / 13, 62 / 55 | 20 / 50 |
| | in / out | 35 / 15 | – | 25 / 15 |

CDC forearm reads: palm down 82 women, 77 men; palm up 91 women, 85 men. CDC ankle: up 14 / 13, down 62 / 55.

Clavicle has no clinical chart value; the test value follows 1.1.

### 3.2 Lists that real people use

| Who | Poses |
|---|---|
| Figgins [FIG] | fingers, wrist, elbow, shoulder, clavicle, head and neck, spine from top to bottom, hip, knee, ankle, toe; then arm in front, sitting, rising on toes |
| MetaHuman body solvers [MH-209] [MH-134] [MH-CHG] | names carry the angle: `upperarm_out_85`, `upperarm_out_110`, `upperarm_fwd_110`, `upperarm_in_35`, `lowerarm_in_75`, `lowerarm_in_90`, `thigh_bck_90`, `calf_back_90`, `calf_back_120`, `hand_up_90` (side tags left out) |
| Lida [LIDA] | knee 0, 45, 75, 95, 110, 125, 135 with 0 and ±10° roll; legs 60° apart each; 35° apart + 45° hip + 80° knee; one leg 65° out; 75° up with a 100° knee; forearm ±70° with 40° hand; ankle +25/−30 with 18° toe |
| deepbuild [DEEP] | shoulder 170 sideways, elbow 140, hip 110 with knee 130, neck ±70, forearm 90 |
| Two joints at once | hip + knee (sitting, squat), shoulder + elbow (hand behind head), forearm + wrist. Single-joint poses miss these (inference, but every list above has some) |

- **Epic's own ROM clip for the body: not confirmed.** The ML Deformer guide makes random poses instead, 5,000–25,000 of them, 15,000 as the usual number, inside limits set per joint [ML].
- **Mixamo clips** are used for a quick check [TRAJ]. Naughty Dog used a captured range-of-motion clip for the first pass and then the game itself [U2].

### 3.3 Two rules for the picture

- Always the same camera, same pose, before and after side by side. Front, side and the direction the fold opens to.
- Look at the outline first, then at the checker texture. Outline shows lost volume; checker shows stretch and smear.
