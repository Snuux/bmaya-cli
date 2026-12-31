# Skeletons and mirroring

- `bmaya bones [ROOT]` lists the joints at the bind pose: parent, position, bone length, jointOrient, which axis points at the child (`aim`), the left/right `twin` and how many vertices it moves. It reports whether twins mirror each other (`behavior` like `mirrorJoint`, or `orientation`), joint names used twice, bad scales, unweighted joints, and plain transforms between joints, which FBX writes as extra nodes. Name a joint for its chain, or a skinned mesh for its skeleton.
- `bmaya bones hand --against game/hand.fbx` compares with a game file (`.fbx`, `.glb`, `.gltf`): names (`--rename "{}_r"` maps them), parents, positions (the file's unit converted to the scene's), axes, bone proportions. A skeleton that is the same but scaled, turned or moved shows as one `fit`; joints that differ after it are in `moved`. Run it after building a skeleton for the game and before exporting, instead of parsing or importing the file.
- `bmaya bones ROOT --orient keep` moves a rest turn left in rotate into jointOrient and keeps the axes: rotate reads 0 at rest, so one channel turns the joint the way it looks. Use it instead of freezing rotations, which Maya refuses on skinned joints. `--orient world` gives the joints the world's axes, `--orient xy` points +x at the child and +y up, `--orient=-zy` points -z at the child. Joints stay in place and every skin is compensated, so the mesh does not move. Do this before animating: joints with rotation keys are refused.
- `bmaya bones ROOT --bind` stands the skeleton where the meshes were bound. Keyed joints keep it only until the frame changes (`shot`, `playblast`, `motion` change it).
- `bmaya skin MESH --rebind` makes the current pose the bind pose and keeps the mesh as it shows now: pose the joints into a new rest pose, then rebind. Vertices shared by several joints drift a little if you pose back. `--keep-shape` keeps the bound shape instead, for joints moved to new places.
- `bmaya mirror hand_r` builds the other side across x through 0 in one undo step: the mesh right side out, twin joints made like `mirrorJoint` and named by side, the weights copied vertex for vertex with the joints swapped. A joint name mirrors only its chain. The copy is named after its twin (hand_r gives hand_l); `--name` names it otherwise, `--axis x=12.5` moves the plane. Use it instead of `mirrorJoint` plus a scale -1 freeze and a re-skin.
- `bm.turn`, `bm.aim`, `bm.twist` in `exec` rotate joints around world axes (`bmaya guide code`).

```python
# a chain of joints
cmds.select(clear=True)  # otherwise the new joint parents under the selection
joints = [cmds.joint(name=n, position=p) for n, p in
          [("spine_01", (0, 0, 0)), ("spine_02", (0, 50, 0)), ("spine_03", (0, 100, 0))]]
cmds.joint(joints[0], edit=True, orientJoint="xyz", secondaryAxisOrient="yup",
           children=True, zeroScaleOrient=True)
```
