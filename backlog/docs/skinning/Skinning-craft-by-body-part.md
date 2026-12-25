---
id: doc-3
title: 'Skinning: craft by body part'
created_date: '2026-12-25T13:16:32Z'
labels:
  - skin
---
Web research, 25 December 2026. Keys like [LIDA] point to the list in "Skinning: sources". A line marked **not confirmed** has no source that could be opened, **inference** is the researcher's own conclusion.

**Five things to take from it**

1. Bad joints come from four causes, in this order: joint in the wrong place, too few loops, wrong bones owning the area (underarm, groin), blend width. Painting fixes only the last two.
2. Plain linear skinning cannot hold a deep elbow or knee whatever the weights. A half-turn helper joint does. One team measured it: knee 0.56 → 0.86, elbow 0.48 → 0.87 at 130° (1.0 = no collapse) [LIDA].
3. The underarm is not a smaller copy of the top of the shoulder. It belongs mostly to the chest and spine. All sources that treat it agree on that much; they disagree on how sharp the border is.
4. Numbers per loop are rare in print. The best set is two old Autodesk 3ds Max lessons [AD-U] [AD-L]. They are quoted in the tables.
5. Agents get better at skinning when they have test poses and a number that moves with each fix. This is measured in a 2026 benchmark [BA]. A picture alone was not enough.

## 1. Body parts

### 1.0 The rules that hold for every joint

| Question | Rule | Source |
|---|---|---|
| Loops at a bend | 3 at the very least | [BUG] |
| | 2 on each side of the joint | [MEK] |
| | 8–12 at knees and elbows of a professional model | search summary only |
| Middle of the blend | on the joint line, 50/50 | [AD-U] [EL4] [TRUE] |
| Width of the blend | fades out over 1–2 loops each way | [EL4] |
| | 50/50 on 2–3 loops, pure bones above and below | [TRUE] |
| | with a half-turn helper: ±6.5 cm at the knee, ±8 cm at the elbow, on the author's own characters; ±4.5 and ±6 cm left a dent behind the knee | [LIDA] |
| Steepest step | no edge changes one bone's weight by more than 0.5; a ramp over 3 edges passes. The check covers ±10 % of the parent bone around the joint | [DEEP], a proposal, not tested in production |
| Influences per vertex | 4 for games; 3–5 was the limit of what a person can manage; up to 8 on PC or film | [U2] [BRE] [CAVE10] [EL4] |
| Bones in one blend | paint with only two bones unlocked; the pelvis needs 3–4 | [CAVE10] [BUG] |
| Quads in the bend | at least 95 % quads, at most 2 poles in the bend zone | [DEEP], proposal |

**Where sources disagree on width.** "1–2 loops" and "±8 cm" are not the same thing. The narrow rule is for two bones without a helper: a wide blend there loses volume. The wide rule needs a helper that turns half way (inference from comparing [TRUE], [EL4] and [LIDA]). Without a helper use narrow, with a helper use wide.

### 1.1 Shoulder and clavicle, top side

| | |
|---|---|
| **Shoulder joint** | Far enough out, above the line of the elbow. Too far in and the shoulder caves in [BUG]. |
| **Clavicle joint** | Beside the sternum, on the front, not on the centre line [FIG]. A pivot exactly at the sternum widens the shoulders when they move forward; games put it deeper inside the body [LEH]. |
| **Blend width** | No source gives a number for the shoulder: **not confirmed**. |
| **Weights** | First give the shoulder vertices to the clavicle at 1.0. Then give the uppermost arm vertices partly back to the upper arm [AD-U]. |
| **Order** | Take scapula and clavicle out at first. Balance upper arm, shoulder and spine. Add the scapula and clavicle back at a very small value [CAVE10]. |
| **Helpers** | See 1.3. |
| **Usual mistake** | Clavicle too weak: the shoulder collapses when raised [SES]. Test pose raises the arm without the clavicle, so good weights look bad [FIG]. |
| **How to see it** | Arm at 90° and 150–170° sideways, seen from front and back: a dent where the deltoid should be round. |

**How far the clavicle turns: people disagree.**

| Who | Claim |
|---|---|
| Mark Dygert [PC1] | about 20° at extremes; it need not move until the arm reaches the T |
| pior [PC1] | starts to rise after horizontal |
| HippyDrome, quoted in [PC1] | up to about 30°. The original page is gone: **not confirmed** at the source |
| CAVE [CAVE04] | automatic clavicle 0.05 of the arm's turn, automatic scapula 0.5 of it |
| samleheny [LEH] | forward 45°, back 17°, up 30°, down 16° |
| Pins in the bones of 12 people [LUD] | raising the arm: clavicle up only 6°, back 16°, rolls 31° about its own axis; the scapula turns up about 40° |
| Rule of thumb [RHY] | first 30° is the arm alone, then 2° of arm for 1° of shoulder blade |

The real clavicle hardly rises; the shoulder blade does the work. A game rig without a scapula lets the clavicle play both parts, so 20–30° up is a fair test value (inference).

### 1.2 Armpit

| | |
|---|---|
| **Who owns it** | Mostly the spine or chest, about two thirds, with part to the clavicle [PC1]. No weight from the shoulder joint at the underarm point; upper spine and clavicle instead [SES]. Weighted differently from the top of the shoulder: upper spine and ribcage [AD-U]. |
| **Border** | Three opinions. A clear line: inner arm to the upper arm, torso to the chest [TRUE]. A hard crease under the arm on the main bones, softened by roll bones [PC2]. A soft blend, accepting some stretch [PC1]. |
| **Front fold** | Belongs to a pectoral helper if there is one [TA1]. |
| **Topology** | A mesh modelled without an armpit does not deform well there [PC1]. In one 2026 thread a redone topology and joint position fixed what painting had not [BA1]. |
| **Usual mistake** | Too much upper arm in the underarm: a spike or a web from arm to ribs when the arm goes up [SES]. |
| **How to see it** | Arm at 150–170°, from the front and from below at 45°. A flat sheet between arm and ribs, or a spike. Then arm down at the side: the same vertices must not sink into the ribs. |
| **The trade-off** | Bulge with the arm down or stretched texture with the arm up. Both cannot be zero with weights alone [PC1]. |

### 1.3 Shoulder helpers

| Setup | What it is | Source |
|---|---|---|
| Minimum | **pectoral** (centre of the ribcage → 1/4–1/3 down the humerus) and **front deltoid** (middle of the clavicle → 1/4 of the humerus). Enough for the front crease | [TA1] |
| Fuller | plus top deltoid (above the outer clavicle → 1/3), teres (scapula → 1/3, back), trapezius (scapula → neck) | [TA1] |
| Three aims | joints above, behind and below/front that aim at targets on the elbow, parented to the chest, each with limits (pectoral only forward, infraspinatus only back). The author says it removed about 75 % of corrective shapes; works for hips | [SHIP] |
| Half-turn | spacer joint in the deltoid at about half of the arm's turn, allowed to stretch | [WIKI] |
| Roll | upper arm roll joint with 50 % of the arm's roll, and a clavicle roll joint with 50 % | [PC2] |
| **MetaHuman (official)** | driver `upperarm`, driven `upperarm_twistCor_01`, `_02`, `upperarm_out`, `_in`, `_fwd`, `_bck`, under `upperarm_correctiveRoot`; also `clavicle_pec` and `spine_04_latissimus` on the surface | [MH-BODY] [MH-CHG] |
| MetaHuman twist | joints at 1/3 and 2/3 of the upper arm [MH-BODY]; twist blend 0.8 / 0.2 [MH-CHG] | |

Corrective joints of the MetaHuman lie **on the skin surface**, not on the bone line, and for thick clothes they are moved out to the cloth [MH-BODY].

### 1.4 Elbow

| | |
|---|---|
| **Joint** | One hinge, one axis [PLU]. Inside the arm where it really turns [SORC], slightly bent in the bind pose [EL4]. |
| **Blend** | See 1.0. 50/50 on the joint line. |
| **Inner / outer** | The outer side stays with the upper arm longer [EL4]. The forearm has priority over the upper arm at the joint [AD-U]. |
| **Helper** | Half-turn joint: child of the upper arm, head at the joint centre, 0.5 of the forearm's turn [LIDA] [PLU] [ARI]. Exaggerate its push so small weights are enough [PLU]. Or two joints, front and back, that move away as the arm bends [FIG]. |
| **Where the helper's weight goes** | On the outer side. The inner fold keeps the plain two-bone weights [LIDA, shown for the knee]. |
| **Usual mistake** | Thin elbow, or a point like a hose bent in half. Without a helper the elbow always looks round and soft [BRE]. |
| **How to see it** | 90° and 130–145°, straight from the side of the hinge. Compare the thickness across the joint with the bind pose. |

### 1.5 Forearm twist and wrist

| | |
|---|---|
| **Twist joints** | Three evenly spaced from elbow to wrist, each close to 1.0 on its own section with a small fade [FIG-T]. CAVE uses three in the forearm and three in the upper arm [CAVE04]. Manny has two per segment [COS]; MetaHuman puts them at 1/3 and 2/3 [MH-BODY]. |
| **Shares** | 33/66 with two joints passes a 180° tube test [DEEP]. One rigger uses 0.5 and 0.35 of the wrist [TA2]. |
| **One twist joint only** | gradient 0 at the elbow → 0.5 in the middle → 0 at the wrist [TRUE]. |
| **Wrist loop** | start at 50/50, usually ends near 0.7 forearm [AD-U]. |
| **Helpers** | Ellie's wrist in The Last of Us uses three moving joints [BRE]. MetaHuman has wrist poses in its solver; Epic's stylised example added two more for a thick cuff [MH-BODY]. |
| **Drive** | Automatic twist can flip near gimbal lock; one author prefers a manual control [FIG-T]. |
| **Usual mistake** | All the roll at the wrist: candy wrapper. Elbow roll that belongs to the shoulder [TA2]. |
| **How to see it** | Hand rolled ±80–90°. The narrowest section of the forearm against the bind pose. Then wrist up 70°, down 80°. |

### 1.6 Hip, groin and buttock

| | |
|---|---|
| **Joint** | At the real hip centre inside the body. A placement in numbers: **not confirmed** (the best known source, HippyDrome, is offline). |
| **Start** | Pelvis 1.0. Crease vertices 0.5 thigh, the lowest three more thigh. Torso vertices 0 thigh. On the centre line equal parts of both thighs, then raise the pelvis [AD-L]. |
| **Front / back** | Tight crease in front, soft at the back [EL4]. |
| **Buttock** | Raise the thigh weight until the fold under it looks right [AD-L]. |
| **Bones in the blend** | 3–4 unlocked at once, unlike other joints [CAVE10]. |
| **Helpers** | A stretchy joint from the front of the pelvis (ASIS) to 1/3–1/2 of the femur for the front crease [TA1]. The three-aim shoulder setup also works here [SHIP]. Leg roll joints, and spread the twist further down the thigh [TA2]. MetaHuman turns its thigh swing joint by 0.6 [MH-CHG]. |
| **Usual mistake** | Thigh weight on the belly; the other leg pulled along; buttock flat at about 55° [BRE]. |
| **How to see it** | Thigh forward 90–120° with the knee bent, from the side and from below. One leg up 65–75° sideways: does the other thigh move? |

### 1.7 Knee

| | |
|---|---|
| **Joint** | Inside the leg, not on the kneecap [SORC]. Too far forward or too high is the classic error [TA2]. |
| **One or two joints** | Pluralsight: elbow single, knee double [PLU]. Game skeletons that I saw (Manny, MetaHuman) keep one and add helpers [COS] [MH-1103]. |
| **Weights** | Thigh 1.0 and calf 1.0 first. The lower half of the knee stays mainly calf; the thigh grows from half way up the kneecap [AD-L]. |
| **Front / back** | Front: helper weight. Back: plain thigh/calf weights, so the fold closes. A helper spread evenly all round pinched the back of the knee [LIDA]. |
| **Hand work** | The wrinkle vertices behind the knee one by one [AD-L]. |
| **Topology** | More rows alone did not fix a collapsing back of the knee [LIDA]. |
| **Contact** | Thigh and calf start to touch near 126–128° on one measured body [AM-2800]. Beyond that no weight is right; a shape or a helper decides. |
| **Correctives** | 1–2 per knee [TA2]. |
| **How to see it** | 90° and 130° from the side; the front must stay round. Then from behind for the fold. |

### 1.8 Ankle and foot

| | |
|---|---|
| **Weights** | Foot 1.0 to the ankle joint. Loop on top of the ankle calf 1.0, next loop down 0.5/0.5. Mid-foot loop towards the toes 0.6–0.7 [AD-L]. |
| **Helpers** | MetaHuman has `ankle_fwd` and `ankle_bck` on the surface [MH-CHG]. |
| **Bony ankle modelled into the mesh** | A known question with no answer in the source [WIKI]. **Not confirmed.** |
| **How to see it** | Toes down 50°, foot up 20°, toe bend 18–30°. The heel must stay hard. |

### 1.9 Neck and head

| | |
|---|---|
| **Weights** | Three loops. Neck weight from top to bottom 0.25, 0.5, 0.75, then 1.0 at the base with clavicles 0.5 at the sides. Front centre: bottom 0.6 neck + 0.2 each clavicle, the upper two 0.65 + 0.175 each [AD-U]. |
| **Head** | 1.0 above the jaw line [EL4]. It must not reach the chest [AD-U]. |
| **Bones** | 1–2 neck joints [EL4]. |
| **How to see it** | Head turned 60–70°, nod ±45°, tilt 45°. The collar line and the throat. |

### 1.10 Fingers and thumb

| | |
|---|---|
| **Finger joint** | Joint loop 50/50, the loops on each side 1.0: three loops per joint [AD-U]. |
| **Knuckle** | 0.5 palm; just beyond it 0.25 palm [AD-U]. |
| **Nails** | Rigid [CAVE10]. |
| **Helper** | MetaHuman gives finger joints a half turn, now through its pose solver [MH-CHG]. |
| **Thumb** | One bone fewer than the fingers. Its axis must be set by hand: a wrong one makes an ugly twist (Reallusion manual, search summary only). |
| **Thumb web** | Autodesk's example: an influence object between thumb and index finger, scaled Y 0.7 → 0.8 and Z 0.7 → 1.0 as the thumb turns 40° to the palm [AD-HAND]. |
| **Thumb root weights** | **not confirmed**: no source with numbers. |
| **How to see it** | Fist (90/100/90°), fingers spread, thumb across the palm. Look at the knuckles and at the palm. |

### 1.11 Spine and belly

| | |
|---|---|
| **Joints** | 3–5 in the spine [EL4], nearly straight [TRAJ]. |
| **Weights** | Lower belly 0.5 pelvis / 0.5 first spine joint [AD-U]. Long even blends from joint to joint. |
| **Belly** | Big belly: a small chain of its own pushed forward by about half the belly's size, driven by hips, chest and mid-spine [WIKI]. |
| **How to see it** | Bend forward 45–60°, back 25°, sideways 25°, twist. A fold at one loop means a step in the weights. |
