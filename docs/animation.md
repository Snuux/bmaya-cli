# Animation

An agent writes keys with `bmaya exec` and `maya.cmds` like any other change. What it cannot do is watch the result play, so bmaya gives it the motion in numbers and in pictures it can read.

## Frames and clips

Every command that takes frames reads the same spec: `1,12,24`, a range `0:30` (both ends included) or `0:30:2`. Frame 0 is a frame. Frames before 0 are written the same way: `--frames -10:20`.

`--clip NAME` takes a clip's range instead. Clips are read from the Game Exporter (`gameFbxExporter` `animClips`) and from time slider bookmarks; `bmaya clip` lists them. `bmaya export --clip NAME` bakes one clip.

## Clips

`bmaya clip` lists the clips, one entry per name: a Game Exporter row and a bookmark of the same name are one clip. Each has its `range` (both ends are frames of the clip, as the Game Exporter keeps them: a clip of length 90 from frame 0 ends on frame 90), `length`, `exporter` and `index` of its row, `bookmark`, `export: false` when the row is switched off, and how many `keys` lie inside. `exporters` names the animation Game Exporter nodes. `bmaya clip NAME` shows one.

`issues` says what is off:

- a row and a bookmark of one name with different ranges;
- clips that overlap;
- rows with export off, and bookmarks with no row when the scene has rows: neither is exported by `bmaya export --game-exporter`;
- clips with no keys;
- keys far from every clip, left by a clip that was removed;
- bookmarks that are `unknown` nodes because the scene was opened without the `timeSliderBookmark` plug-in.

`outside` lists the spans of keys in no clip, with the nearest clip and how far it is. Spans right next to a clip are the extra keys a loop keeps one period past its ends so its curves run smoothly through the seam.

Edits, each one undo step:

| Command | Does |
|---|---|
| `bmaya clip NAME --add 0:90` | A row in the scene's animation Game Exporter node (`--node` when there are several; with none, only a bookmark) and a bookmark, on frames 0 to 90. |
| `bmaya clip NAME --add 90` | The same, 90 frames long, starting `--gap` frames (20) after the last clip, and past the keys its loop keeps after its end, on a multiple of 10. `--add=-30:0` for frames below 0. On a clip that is only a bookmark, `--add` gives it a row. |
| `bmaya clip NAME --set 0:120` | Moves the range of every row and bookmark of that name. `--set 120` keeps the start. |
| `bmaya clip NAME --remove` | Takes out the rows and bookmarks. Rows after it move down one place, as the Game Exporter's own delete does: its window and export read rows 0 to size-1 only. `--keys` also clears the keys inside the range and those its loop keeps past its ends, but not frames another clip shares. |

Rows in a model exporter or a referenced exporter, a referenced or locked bookmark, and an exporter whose rows skip an index or have no name are reported and not edited. The animation range grows to hold a new or moved clip. Bookmarks are made with `createNode` after loading their plug-in: the bookmark API needs a window (`$gPlayBackSlider`), and a bookmark node made while the plug-in is not loaded comes back as an unknown node.

Keys stay where they are when a clip moves: `--set` changes the range, not the animation.

## Checking motion

`bmaya motion [NAMES]` (a group means everything under it, a skeleton's top joint, or a locator or control above it, the whole skeleton) samples the world position and rotation of nodes on every frame, the way playback shows them (IK, constraints, expressions), and reports:

| Issue | Means |
|---|---|
| `pop` | A node moves or turns in one frame far more than in the frames around it. |
| `flip` | A node turns 90° or more in one frame. |
| `loop_pose`, `loop_speed` | With `--loop`: the last frame does not repeat the first pose, or the motion does not continue smoothly through the seam. Measured relative to the common parent. |
| `bone_length` | A joint slides on its parent, so the bone changes its length from `min` to `max` (`share` of the usual one); `why` names what moves it. Left out: a limb that stretches as a whole (the bone before or after grows by the same share), a scale, hips over a root, twist and helper joints, props, everything on the head. |
| `foot_slide` | With `--contacts`: a foot slips while its sole is on the ground, by `slide`. For a cycle in place the planted feet share a treadmill speed, which is subtracted and reported as `treadmill_speed`. |
| `below_ground` | With `--contacts`: a node under `--ground` (default 0). |
| `euler_jump` | A rotate curve changes by more than 180° between two keys. The issue carries the `cmds.filterCurve` call that fixes it. |
| `clip_edge` | A channel has keys before and after a clip's first or last frame but none on it, so the pose there leans toward the next clip. |
| `subframe_keys`, `stray_keys` | Keys between whole frames, or outside every clip. |

Thresholds scale with the size of what is checked (`size` in the result, scene units), so they hold for a coin and for a giant; `limits` shows them. A descendant that only inherits its parent's problem is counted under the parent as `children`. `--values` adds world positions per frame, `--attrs` lists attributes per frame; both stay under 3000 numbers.

## Measuring motion

The same `bmaya motion` call says how the character moves, not only what is wrong. The reply carries a short summary; `--save` writes every frame to a file.

```bash
bmaya motion root --clip walk --loop --contacts foot_l,foot_r --save walk.csv
```

| In the reply | Holds |
|---|---|
| `joints` | Per joint its name, what the angle is `against` (its parent, or `ground`), the smallest and largest angle, the peak speed in degrees per second and the frame of it. |
| `contacts` | Per contact the frames it stands (`planted`), the `share` of the time it stands, and `slide`: how far it slipped in one stance, in scene units. |
| `cycle` | With `--loop`: length in frames and seconds, the `stride`, the `leg` length at rest and `stride_to_leg`. A clip that repeats the cycle several times gives one cycle. |

A clip without a cycle or without contacts has no such fields. All the frames you name are measured, also those outside every clip; only the step from one clip into the next is not compared.

Which joints: the legs of the `--contacts` (hip, knee, ankle, and the tilt of the foot against the ground), else up to 8 joints that turn most. `--joints upperarm_r,lowerarm_r` names others; `*` and `?` work.

What an angle means:

- 0 is the rest pose. `rest` in the reply says where that pose comes from: `bind`, the pose the skin was bound in; `zero`, all rotate values at 0; `built`, for a skeleton that has neither, a pose made up from its bones: limbs straight down, feet flat on the ground. With joints of several skeletons it names each of them: `bind, zero`.
- Bending is positive: a knee or an elbow that bends, a thigh or an arm that swings forward, toes that come up, a back or a head that leans forward. For the foot against the ground, heel up is positive.
- The angle comes from the world poses, so it is the same whichever way the local axes point, and whether keys, IK or a constraint turn the joint. Left and right read alike.
- A joint that turns about several axes gives the part of its turn about its bending axis. The JSON file has the whole turn as well.
- With a `built` rest pose legs read as well as with a real one, elbows less: an elbow whose arm is rolled can read up to about 15 degrees too little. A skeleton with its skin or its joint orients does not have this.

A foot stands from heel strike to toe-off: the point under the ankle and the joints below it are judged together, so name the ankle joint and the toe joint is taken along. `slide` follows the point the foot stands on, so rolling over the toe is no slip, and for a cycle in place the treadmill speed is taken off. The frame a foot lands in is not counted. `foot_slide` names the slips that get further than 2 % of `size`; its `slide` counts the frames of the issue only.

The ground is where a foot comes to rest, so a walk up stairs or a slope through the world has the same stances as one on a flat floor. A leg that is over the other one from the first frame to the last does not stand. In a fall, where both feet are in the air all the time, their lowest place passes for the ground: leave `--contacts` out.

`--save FILE.csv` writes a row per frame. The column names carry the unit: `calf_l_deg`, `calf_l_deg_s`, `foot_l_ground_deg`, `foot_l_height_cm`, `foot_l_slide_cm`, `foot_l_planted` (1 or 0), `phase` (0 to 1 from the landing of the first contact). `--save FILE.json` writes the whole report, with the legs seen from the side and the issues. Neither needs Maya or bmaya to read.

### One sheet

```bash
bmaya motion root --clip walk --loop --contacts foot_l,foot_r -o walk.png
```

`-o FILE.png` draws the motion on one sheet, 1920 x 1080 or `--size N` wide (1280 to 3840), and adds `path`, `width`, `height` and `at`, the frame it shows, to the reply. The numbers on the sheet are the numbers of the reply and of `--save`.

| On the sheet | Shows |
|---|---|
| Joint angles | A chart per joint, up to 8 (`--joints` picks them). |
| The character | In the middle, at one frame: the model with its bones over it, those of the measured joints in red, and a line from each chart to its joint with the angle there. |
| On the ground | With `--contacts`: when each foot stands. |
| Angular speed | All the joints together, the fastest in red. |
| Issues | Each one numbered and told, its number on the charts at its frame and on the leg. |
| Tables | Smallest and largest angle, peak speed and its frame; the share of time a foot stands and how far it slips. |
| Leg trail | With `--contacts`: the leg from the side at even times, dark while the foot stands. |

With `--loop` the charts go over the phase of the cycle, from 0 where the first contact lands, with the frames in a row above. Without it they go over the frames. What a clip does not have is left out and the rest takes its place.

The character is shown at `--at FRAME`, one of the frames of the report. Without `--at` it is the frame where the first issue of the list begins, or the first frame when nothing is wrong. That frame is marked on every chart, on the bars of the steps and on the speed. The view is from the right side, or from the left when only joints of the left side are measured, turned a little to the front. Other models, controls and lights are not in the picture; a skeleton without a model is drawn as bones. Fingers and helper joints are left out unless they are measured. The charts go down in the order in which their lines do not cross. The scene, its cameras, the time and the selection stay as they were, in a Maya with a window and without one. An animated object without a skeleton gets wider charts instead of a picture. A clip in which no joint turns has nothing to draw: `-o` then fails and says what to name.

### The sheet as a film

```bash
bmaya motion root --clip walk --loop --contacts foot_l,foot_r -o walk.mp4
```

With `-o FILE.mp4` or `-o FILE.gif` the clip plays on the sheet, at the frame rate of the scene: the character moves, the frame runs over the charts and the angles beside them count. It is for people. An agent cannot watch it and reads the PNG, so `next` in the reply names that call.

- Each frame is the sheet of that frame. The charts, their order and the camera are the same in all of them, picked for the whole clip, so the lines to the joints may cross for a moment where they would not on a sheet of one frame.
- A character that walks away stays in its place: the camera goes along with the body, evenly, and the grid on the ground goes by. The grid stands still in the world, or goes with the ground of a cycle in place, so a foot that slips is seen to slip on it.
- The reply is that of the sheet, with `film`: how many frames, their rate and how long it took. `--at` picks one frame, so it does not go with a film.
- ffmpeg joins the frames. Without it on PATH they stay as PNGs in a folder beside the output, `path` names it and `encoded` is false.
- A frame takes about 0.3 to 0.5 seconds. They come from Maya in chunks, as with [`playblast`](#preview-for-people), so a long clip does not time out.

### Against another clip

```bash
bmaya motion root --clip walk --loop --contacts foot_l,foot_r --save before.json
# change the clip
bmaya motion root --clip walk --loop --contacts foot_l,foot_r --against before.json -o walk.png
```

`--against A,B` compares the clip with others: clips of the scene by name, or `.json` files that `--save` wrote, from this scene or another one. Nothing is compared until you name something, and bmaya has no norm of its own: a difference says what is different, not what is wrong.

| In `against` | Holds |
|---|---|
| `samples` | Per sample its name and frames, whether its `skeleton` is the `same` or an `other` one, what it was `lined_up` by, the joints with `no_pair` in it and those of its own that are `not_here`. `to` is the last frame a shorter sample reaches. |
| `joints` | Per joint, the most different first: how far the clip is `off` where that is most (above the sample is positive), `at` which frame of the clip, the `mean` difference, and the numbers of the `sample`. |
| `contacts`, `cycle` | The sample's numbers for each foot and for the cycle. |

`outside` lists the numbers of the clip that are out of the sample's: by more than 1 degree, 5 % of a speed (5 degrees per second at least), 3 points of a share, 10 % of a slide or 2 % of a length. With several samples every number is a pair, the lowest and the highest of them, and only what is out of that range counts as off.

How the two are laid over each other:

- Cycles go by phase, whatever their length, from the landing of the first contact both have; one of the same length goes frame by frame when that is closer, as a clip before an edit is. Anything else goes by seconds from its first frame. Measure both with `--loop` or both without.
- On one skeleton the angles are counted from one rest pose and nothing is moved, so a knee that is bent too far all the time shows. bmaya tells a skeleton by its bones, not by its names.
- On another skeleton 0 is another pose, so the mean of each angle is lined up first, and `shift` says how many degrees were added to the sample.
- Joints pair by name, then by name without namespace and group, then by side and place in the limb: `calf_l` goes with `mixamorig:LeftLeg`, and `pair` says so.

On the sheet the sample is blue, under the red of the clip: a line for one, a range with its middle line for several. A black line joins the two where they are furthest apart. In the tables the sample's numbers stand under those of the clip, which turn red when they are out of them.

## Rigs

`bmaya rig [ROOT]` lists what an animator keys: transforms with curve shapes and anything already keyed, or the joints when there are no controls. For each control it shows keyable attributes, `driven` ones (a key there does nothing), values that differ from the default, limits, rotate order and keys. Then IK handles with their pole and driver, constraints, switch attributes such as `ik` that drive `ikBlend`, visibility or constraint weights, and character sets. Each list is cut at 10 to 60 entries; `--limit N` lists N of everything.

Two fields come before the lists:

- `issues`: the end of an IK chain that a constraint moves as well, then where the left side differs from the right in what drives a joint or an IK handle (`hand_l is driven in translate and rotate by a parentConstraint to arm_l_ctrl; hand_r in rotate by an orientConstraint to arm_r_ctrl`) or in what can be keyed on a control.
- `handover`: what is left to do before somebody animates the rig. `master` is the control that takes all others along, `no_master` lists those that stand side by side; `not_at_zero` controls without keys that have a value; `scaled` nodes with a scale other than 1; `unlocked` on how many controls scale and visibility can be keyed; `dead_attributes` added attributes that drive nothing; `inside_the_mesh` controls whose curve is inside the skin all round, where nobody can click them.

`bmaya rig [ROOT] --limits -o limits.png` tests what a finished clip does not show: what the rig does when a control is pulled further than the limb can follow.

- An IK control goes 1.3 lengths of its limb along each world axis, and to where the limb is well bent on each side of its top (`to +y`). A pole goes 150 degrees round the limb to each side (`+around`). A control that turns a limb turns 120 degrees about each of its channels. Every way is walked in steps, out and back.
- `worst` lists the failures, worst first: `pulled` (the joint left its place on its parent, by `size` and by `share` of the bone), `jump` (the joint moved by `size` while the control went one small `step`) and `not_back` (the limb stood otherwise on the way back). `at` is how far the control went, `with` the values that put it there again, `why` what moves the joint where the scene says so.
- IK that goes straight when the target is too far is right, and so is a limb whose bones all grow alike; that one has its `stretch` in `controls`.
- `aside` counts helper joints that the rig moves a little aside as a limb bends, up to a tenth of the limb: a half joint pushed out of the fold is meant to do that, so it is no failure.
- `controls` has a line for each control tested, `skipped` names those that move the whole body, less than two bones or nothing. `--controls A,B` tests the named ones whatever they move; one that moves several limbs has them all in `limbs`, with `limb` and `length` of the longest.
- `untested` names the limbs that no tested control took along: those of the IK handles, and the other side of a limb that was tested. `ok` is false as long as there are any.
- The end of an IK chain that a constraint moves as well (a `parentConstraint` on the hand) stands first in `issues`: the handle turns the bones by where the hand is and the constraint puts the hand by where the bones are, so the pose changes with every evaluation, and Maya's own cycle check says nothing. An `orientConstraint` ends it.
- A hand taken over its pole flips the elbow in any rig, so the ways `to` a side stay clear of the pole. The straight ways do not: a flip there means that the pole stands too close to where the hand works.
- `-o` draws up to 6 of the worst states: the limb before in blue, now in red, the joint in a ring. A rig with no failures shows its long limbs at the end of their reach.

The scene comes back as it was, keyed controls included, with nothing on the undo queue. It takes about 10 seconds for a character with 50 controls; the picture of a mesh of 200 000 vertices adds as much again.

## Pictures

- `bmaya shot --clip walk --trail hand_r,foot_l` draws the world path of up to 4 nodes: a dot per frame (spacing), a numbered dot per key, a ring where the node is on each tile.
- `bmaya shot --fit hero` frames the nodes on every frame of the shot through a temporary copy of the camera. The camera itself is not moved.
- `bmaya anim NAME --plot -o curves.png` draws a node's curves like the Graph Editor, with clips shaded and red ticks on Euler jumps.

## Preview for people

`bmaya playblast walk.gif --clip walk --camera side --fit hero` renders every frame and joins them into a GIF or an MP4 with ffmpeg when it is on PATH; without it, or with a folder as the output, the PNG frames are kept. The frames are sent to Maya in chunks that each finish well within the 50-second reply limit, so a long range does not time out. A frame takes about 0.2 to 0.4 seconds. To see the numbers beside the motion, make [the sheet as a film](#the-sheet-as-a-film).

An agent cannot watch the result, so `next` in the reply is the `bmaya motion ... -o` call that draws the same frames on [one sheet](#one-sheet).

## Limits

| What | Most |
|---|---|
| Frames in a spec | 5000 |
| `motion` | 1000 frames, 200 nodes, 30 seconds of sampling |
| `shot` | 12 tiles, 4 trail nodes |
| `playblast` | 1500 frames |
| `anim --plot` | 12 curves over 2000 frames |
