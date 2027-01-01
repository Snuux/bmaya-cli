# Animating

Writing keys is plain `bmaya exec`. You cannot watch the motion, so read it off one sheet and in numbers after every change:

1. Before keying: `bmaya scene` for fps and the playback range, `bmaya clip` for the clips, `bmaya rig ROOT` for the controls you may key. Set the fps (`cmds.currentUnit(time="ntsc")`) before the first key.
2. Block the key poses with stepped tangents, a few poses per `exec`. Look at them on one sheet: `bmaya shot --frames 0,8,16,24 --fit hero`.
3. Switch to auto or spline tangents, then check:
   - `bmaya motion root --clip walk --loop --contacts foot_l,foot_r -o walk.png`, then open `walk.png`: joint angles, steps and speed over the clip, every issue numbered at its frame, and the character at the first of them. Fix each issue or know why it stays. Stepped keys pop by design, so run it after splining.
   - `bmaya shot --clip walk --camera side --fit hero --trail hand_r,foot_l`: arcs and spacing.
   - `bmaya anim hips --plot -o hips.png`: eases, overshoot, holds, cycle ends.
4. Register the clip: `bmaya clip walk --add 0:32`.
5. When the user wants to watch it: `bmaya playblast walk.gif --clip walk --camera side --fit hero`, or the call of step 3 with `-o walk.mp4`, which plays the clip on the sheet. Films are for people, the sheet is for you: a film does not show you a pop or a sliding foot.

For game clips the last frame of a cycle repeats the first pose (`motion --loop` checks it), and every animated channel has a key on the first and last frame of its clip; otherwise the pose at the clip's edge leans toward the next clip on the timeline.

## Building or changing a rig

Clips that match prove nothing about a rig: they show the poses somebody already made, and the user will pull a control further. In this order:

1. Before weights: `bmaya skin BODY --check ROOT -o joints.png` names every joint that stands outside the body or beside the middle of its limb, knuckles too, and `--mend` moves them all there: skin around a joint 2 cm beside its finger cannot be painted right. `bmaya bones ROOT` names joints and sides that do not mirror.
2. After weights: `bmaya skin BODY --bend` (`bmaya guide skin`).
3. Controls past their reach: `bmaya rig ROOT --limits -o limits.png` takes every limb control beyond the length of its limb in all directions and back, and names a joint pulled out of its socket, a jump and a pose that does not come back. Body, single-bone and custom attributes (foot roll, finger curl) are not in it: hold them at both ends with `bmaya views BODY --row "foot_ctrl.roll=40" --row "foot_ctrl.roll=-40"`. Say how many controls you checked out of how many.
4. Before you change a rig that has clips, save its skin: `bmaya diff --clip walk,run --save before.npz`. In the changed scene `bmaya diff --against before.npz -o worst.png` compares the skin at the same frames, the worst place first. Joints that match to zero are no answer: a helper joint under another parent moved the hips' skin 10 cm.
5. Mend the cause, not the clip: extra keys or a turned head hide a broken control and are in the way of the next edit.

## An attribute that drives a pose (fist, foot roll)

Drive a group over the control, never the control: its channels stay at zero and can still be keyed on top. When the joints have the axes of the world, turn that group about the hinge of the bone and not about X, Y or Z. The other side is the same hinge mirrored: across X, `(x, -y, -z)`.

```python
def spot(node):
    return om.MVector(cmds.xform(node, query=True, worldSpace=True, translation=True))

def curl_group(control, hinge):
    """A group over the control whose rotateX turns it about `hinge`, a world direction."""
    group = cmds.group(empty=True, name=control.replace("_ctrl", "_fist"),
                       parent=cmds.listRelatives(control, parent=True)[0])
    over = om.MMatrix(cmds.getAttr(group + ".parentInverseMatrix"))
    x = (hinge * over).normal()
    y = (x ^ (om.MVector.kZaxisVector if abs(x.z) < 0.9 else om.MVector.kXaxisVector)).normal()
    turn = om.MMatrix([*x, 0, *y, 0, *(x ^ y), 0, 0, 0, 0, 1])
    back = om.MTransformationMatrix(turn.inverse()).rotation()
    cmds.setAttr(group + ".offsetParentMatrix", *turn, type="matrix")
    cmds.setAttr(group + ".rotateAxis", *(om.MAngle(v).asDegrees() for v in back))
    cmds.parent(control, group, relative=True)
    return group

across = spot("pinky_01_l") - spot("index_01_l")  # from index to pinky: curls toward the palm
for side, sign in (("l", 1), ("r", -1)):
    cmds.addAttr(f"hand_{side}_ctrl", longName="fist", minValue=0, maxValue=10, keyable=True)
    hinge = om.MVector(across.x, sign * across.y, sign * across.z)
    for finger in ("index", "middle", "pinky"):
        for number, degrees in ((1, 70), (2, 90), (3, 60)):
            group = curl_group(f"{finger}_0{number}_{side}_ctrl", hinge)
            for value, angle in ((0, 0), (10, degrees)):
                cmds.setDrivenKeyframe(group + ".rotateX", currentDriver=f"hand_{side}_ctrl.fist",
                                       driverValue=value, value=angle,
                                       inTangentType="linear", outTangentType="linear")
```

A foot roll: under the foot control a group at the heel, under it one at the ball, under that an empty group at the ankle. The point constraint of the IK handle and the orient constraint of the foot go to the ankle group instead of the control; `roll` below 0 turns the heel group, above 0 the ball group. The toe keeps its own control, so it stays on the ground. Find the old constraint by `cmds.nodeType(node) == "pointConstraint"`: `listRelatives(type="pointConstraint")` gives the pole vector's too, and without that one the knee flips.

Then look at both ends on both sides: `bmaya views BODY --row "" --row "hand_l_ctrl.fist=10 hand_r_ctrl.fist=10" --fit hand_l,hand_r -o fist.png`, and test the limbs with the attribute held: `bmaya rig ROOT --limits --with hand_l_ctrl.fist=10`. A fingertip inside the palm does not show in a picture: `bmaya audit BODY --inside --with hand_l_ctrl.fist=10` names it, and `next` the joint to turn less. The same goes for every hand or arm you pose.

## Before you hand a rig over

`bmaya rig ROOT` answers most of it in `issues` and `handover`:

1. Left and right alike. `issues` names a joint that a parentConstraint holds on one side and an orientConstraint on the other, and an attribute that only one side has.
2. Channels at zero: `not_at_zero`. Move the value into the group over the control, `cmds.matchTransform(group, control)`, then set the control to 0.
3. No stray scale: `scaled`. A group with -1 that mirrors a side may stay; on other groups and controls `cmds.makeIdentity(node, apply=True, scale=True)`, which fails once a channel under the node is locked, so do it first.
4. Unused channels locked: `unlocked` counts scale and visibility, `keyable` of each control shows the rest. `cmds.setAttr("head_ctrl.sx", lock=True, keyable=False, channelBox=False)`. `dead_attributes` drive nothing: connect or delete them.
5. One master control that takes everything along: `no_master` lists the controls whose groups go under it. Then `bmaya views BODY --row "" --row "master_ctrl.tx=100 master_ctrl.ry=90"`: the same body, moved and turned.
6. No control inside the mesh: `inside_the_mesh`. Scale its points, not the control: `cmds.scale(3, 3, 3, "head_ctrl.cv[*]", relative=True, objectCenterPivot=True)`.
7. `bmaya rig ROOT --limits -o limits.png` and `bmaya skin BODY --bend` once more: these edits move groups and constraints.

## Commands

- `bmaya anim [NAME]` reports curves, key ranges, fps, clips, the skeleton and skin clusters. `bmaya anim hips --plot -o curves.png` draws a node's curves like the Graph Editor: a panel each for translate, rotate, scale and the rest, dots on keys, red ticks on Euler jumps. `--attrs ty,rx` and `--frames` / `--clip` narrow it.
- `bmaya clip` lists the clips (Game Exporter rows and time slider bookmarks, one entry per name) with ranges, lengths and keys, and `issues`: a row and a bookmark of one name with different ranges, overlaps, export off, bookmarks with no row (not exported), clips with no keys, keys far from every clip. Every command that takes `--frames` also takes `--clip NAME`.
- `bmaya clip NAME --add 0:90` makes a clip on frames 0 to 90: a bookmark, and a Game Exporter row when the scene has an animation Game Exporter node (made in File > Game Exporter, Animation Clips tab), so `export --clip NAME` and `export --game-exporter` find it. `--add 90` puts 90 frames after the last clip, `--gap` apart; `--set 0:120` moves its row and bookmark; `--remove` takes it out (`--keys`: the keys inside too). One undo step each. Never set `animClips` attributes or bookmark nodes by hand: without a window the bookmark API fails, and a bookmark made before its plug-in loads becomes an unknown node.
- `bmaya rig [ROOT]` before animating someone else's rig: which controls to key, which attributes are `driven` (keys on them do nothing), limits, rotate orders, IK handles with their pole and driver, switches like `ik` that blend IK and FK. `issues` says first where left and right are driven otherwise, `handover` what is left to do on the rig; `--limit 200` lists everything.
- `bmaya rig ROOT --limits -o limits.png` after you build or change a rig, before you call it done: it takes every limb control past the reach of its limb and back, and lists what fails, worst first. `pulled`: a joint left its parent (a shoulder out of its socket); `jump`: a joint moved far while the control went one small step (an elbow that flips); `not_back`: the way back gave another pose. `why` says what moves the joint where the scene shows it, `with` holds the control there again for `shot` or `object`. IK that just goes straight and an even stretch are fine. `skipped` names what it left out (body controls, single bones), `--controls A,B` tests those too, `untested` the limbs it did not get to, `--with arm_ctrl.ik=1` tests with a switch on. Clean here says nothing about the skin: `skin --bend` checks that, and `diff --save` with `--against` whether an edit of the rig moved it (`bmaya guide skin`).
- `bmaya motion root --clip walk --loop --contacts foot_l,foot_r` checks motion frame by frame: pops, flips, a joint that leaves its bone length (`bone_length`), foot slide, sinking, a loop seam that does not close, Euler jumps, keys between frames, outside clips or missing on a clip's edge. Each issue names the node, the frames and how big it is. Run it after every change; a picture of a pose does not show a one-frame pop. `--values` adds world positions per frame, `--attrs rx,ik` lists attributes per frame.
- The same call measures the motion: `joints` (how far each joint bends, smallest and largest angle, peak speed in degrees per second and its frame), per contact the frames it stands (`planted`), the `share` of the time and its `slide` in one stance, and with `--loop` the `cycle` (frames, seconds, stride, leg, `stride_to_leg`). 0 is the rest pose and bending is positive, whatever way the joints are oriented; `against: ground` is the tilt of the foot, heel up positive. `--joints upperarm_r,lowerarm_r` measures the joints you name, for a punch or a jump; without it you get the legs of the `--contacts`, else the 8 joints that turn most.
- `bmaya motion ... -o walk.png` draws all of that on one sheet and keeps the numbers in the reply. Left: the angle of each joint over the frames (over the phase of the cycle with `--loop`), when each foot stands, angular speed. Middle: the character with its bones at one frame, a line from each chart to its joint, the frame marked on the charts; the first issue picks the frame, `--at 12` another one, and `at` in the reply says which. Right: the issues, a table of the numbers, the path of each leg from the side. The number of an issue stands on the charts at its frame. A clip without `--contacts` has no steps and no legs. It draws 8 joints: `--joints` picks them, for a punch the arms. `--size 2880` makes it larger.
- `bmaya motion ... -o walk.mp4` (or `.gif`) is that sheet as a film for the user: the character moves in the middle, the frame runs over the charts and the angles count. A character that walks away stays in its place and the ground goes by, so a foot that slips is seen to slip. It takes about 0.3-0.5 s a frame, so run a long clip in the background. You cannot watch it: read the numbers in the reply and the PNG.
- `bmaya motion ... --save walk.csv` writes a row per frame (`calf_l_deg`, `calf_l_deg_s`, `foot_l_height_cm`, ...) to read with any tool, `--save walk.json` the whole report. Use it instead of printing numbers per frame through `exec`.
- `bmaya motion ... --against NAME` compares the clip with another clip of the scene or with a file of `--save FILE.json`. Before you change a clip, save it (`--save before.json`); after it, `--against before.json -o walk.png` shows what changed: in `against`, per joint how far it is `off` where that is most, `at` which frame, and the sample's own numbers; on the sheet, the sample in blue under the red clip. `--against walk_a,walk_b,walk_c` gives a range, and `outside` names what is out of it. Cycles go by phase, other clips by seconds. On another skeleton joints pair by name or by place in the limb, the means are lined up (`shift`), and `no_pair` names the rest. Nothing is compared until you name a sample, and a difference is not a mistake: you know what the clip should be.
- Pass `motion` the nodes of the clip you check (a group means everything under it, a skeleton's top joint, or a locator or control above it, the whole skeleton). Without names it takes the selection or every animated node, so other characters' cycles show up as issues. Put every node that touches the ground in `--contacts`, toes included: the joints or the controls, whichever moves with the foot. Leave it out for a fall, where nothing touches the ground. `--fit` takes any node; give it the character's top node or mesh.
- `bmaya shot --clip walk --trail hand_r,foot_l --camera side` draws the world path of up to 4 nodes: a dot per frame shows spacing (close is slow, far apart fast), a bigger numbered dot marks each key, a ring shows where the node is on each tile.
- `bmaya playblast walk.gif --clip walk --camera side --fit hero` renders every frame into a GIF or MP4 with ffmpeg, for the user. Never step `currentTime` and call `shot` per frame. You cannot watch it yourself: `next` in the reply is the `bmaya motion ... -o` call that draws the same frames on one sheet. Long ranges take 0.2-0.4 s a frame; run them in the background.

## Recipes

```python
# set fps and range first, then key
cmds.currentUnit(time="ntsc")  # 30 fps; "film" is 24
cmds.playbackOptions(minTime=1, maxTime=24, animationStartTime=1, animationEndTime=24)
cmds.setKeyframe("crate", attribute="translateY", time=1, value=0)
cmds.setKeyframe("crate", attribute="translateY", time=12, value=50)
cmds.setKeyframe("crate", attribute="translateY", time=24, value=0)
cmds.keyTangent("crate", attribute="translateY", edit=True, time=(12, 12),
                inTangentType="auto", outTangentType="auto")
cmds.keyTangent("crate", attribute="rotateY", edit=True,
                inTangentType="linear", outTangentType="linear")  # also: step, spline, clamped, flat
```

Changing `currentUnit(time=...)` after keying retimes the keys. To keep key frame numbers, pass `updateAnimation=False`.

```python
# key a pose on several controls at once, stepped while blocking
pose = {"hips_ctrl": {"translateY": -4}, "hand_r_ctrl": {"translateX": 12, "rotateZ": -30}}
for node, values in pose.items():
    for attr, value in values.items():
        cmds.setKeyframe(node, attribute=attr, time=12, value=value)
controls = list(pose)
cmds.keyTangent(controls, edit=True, outTangentType="step")
# later, to spline: cmds.keyTangent(controls, edit=True, inTangentType="auto", outTangentType="auto")
```

```python
# close a cycle: every curve gets its first-frame value keyed on the last frame
# (copyKey/pasteKey across several nodes can paste onto the wrong curves)
controls, start, end = ["hips_ctrl", "hand_r_ctrl"], 0, 32
for curve in cmds.keyframe(controls, query=True, name=True) or []:
    value = cmds.keyframe(curve, query=True, eval=True, time=(start, start))[0]
    cmds.setKeyframe(curve, time=end, value=value)
cmds.setInfinity(controls, preInfinite="cycle", postInfinite="cycle")  # loops the preview
```

```python
# Euler flips after rotating by hand, keys between frames, IK and constraints baked to joints
cmds.filterCurve(cmds.listConnections(controls, type="animCurveTA"))
cmds.snapKey(controls, timeMultiple=1)
joints = cmds.ls("|root", dagObjects=True, type="joint", long=True)
cmds.bakeResults(joints, time=(0, 32), simulation=True, sampleBy=1, preserveOutsideKeys=True)
```
