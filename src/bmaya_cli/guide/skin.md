# Skinning

Bind with `cmds.skinCluster` (recipe below) or let `bmaya skin --load` bind for you. Never set weights with `skinPercent` vertex by vertex: it takes about 10 ms a vertex, and when the weights you give add up to a little less than 1 (rounded numbers do), Maya puts the rest on other joints.

- `bmaya skin [NAME ...]` reports each mesh's skin: influences and how many vertices each moves, the most influences on one vertex, influences with no weight, whether the skeleton stands at the bind pose, and what a game engine trips on (over `--max` influences, default 4; weights not adding up to 1; unweighted vertices; dual quaternion; influences that are not joints). `sample` gives vertex numbers per issue; `--verts 0:20` prints those weights.
- `bmaya skin NAME --save w.json` writes a JSON list with one `{joint: weight}` object per vertex, in vertex order: `[{"hip": 0.7, "thigh_l": 0.3}, ...]`. `--load w.json` sets the weights from such a list in one undo step; `{"weights": {"12": {...}}}` sets only the vertices it names. A mesh with no skin is bound to the joints the file names. Write weights you compute yourself to such a file and load it.
- `--rename "{}_r"` (or `"rig:{}"`, or `arm=forearm_r`) maps the file's names to the scene's joints. Keep the quotes: PowerShell reads `{}` as code.
- `bmaya skin NEW --copy-from OLD` gives a remeshed or edited mesh the weights of the closest point on the old one, at the bind pose whatever pose the skeleton is in. `bmaya skin hand_l --copy-from hand_r --mirror x` skins a mirrored copy, pairing joints by name (hand_r/hand_l, L_hand, LeftHand). Alone, `--mirror +x` copies the +x half of one mesh onto its -x half.
- `--prune` drops weights under 0.01 (`--prune 0.05`), `--max 4` keeps the 4 biggest per vertex, `--normalize` makes rows add up to 1. They combine with each other and with the edits above. Every edit is one undo step.
- `bmaya views NAME --style weights --joint J -o w.png` draws one joint's weights, blue none to red all; `--style influence` gives each joint a color. Add `--with lo_r.rz=90` to see them on the bent mesh.
- `bmaya audit` lists the same skin issues, and `bmaya export` reports them before writing.
- `bmaya skin MESH --rebind` makes the current pose the bind pose (`bmaya guide bones`).

## Blend shapes on other meshes

`bmaya transfer body shirt [--targets A,B] [--follow]` carries every target of the body's blend shape to a mesh of any topology (clothes, a retopology, added loops), sampled by closest point. `--follow` makes the shirt's weights follow the body's. Use it instead of rebuilding targets by hand.

## Recipe

```python
# joints and skin
cmds.select(clear=True)  # otherwise the new joint parents under the selection
joints = [cmds.joint(name=n, position=p) for n, p in
          [("spine_01", (0, 0, 0)), ("spine_02", (0, 50, 0)), ("spine_03", (0, 100, 0))]]
cmds.joint(joints[0], edit=True, orientJoint="xyz", secondaryAxisOrient="yup",
           children=True, zeroScaleOrient=True)
# freeze the mesh and delete its history before binding
skin = cmds.skinCluster(joints, "body", toSelectedBones=True, maximumInfluences=4,
                        normalizeWeights=1, name="body_skin")[0]
# then set weights in one call: bmaya skin body --load weights.json
```
