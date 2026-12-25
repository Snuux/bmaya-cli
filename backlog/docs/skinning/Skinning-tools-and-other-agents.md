---
id: doc-6
title: 'Skinning: tools and other agents'
created_date: '2026-12-25T13:16:34Z'
labels:
  - skin
---
Web research, 25 December 2026. Keys like [LIDA] point to the list in "Skinning: sources". A line marked **not confirmed** has no source that could be opened, **inference** is the researcher's own conclusion.

## 4. Tools

### 4.1 Maya itself

| Tool | Script | Good for | Trap |
|---|---|---|---|
| **Closest in hierarchy / distance** | `skinCluster` | works everywhere | distance: one thigh grabs the other [BIND] |
| **Heat map** | `skinCluster` | better start than closest | Autodesk's own page says it "often fails on real-world meshes" [BIND] |
| **Geodesic voxel** | `skinCluster(bindMethod=3)`, `geomBind` | open, crossing and many-piece meshes; several meshes as one body; falloff 0.2, grid 256 [VOX] [GEOM] | **needs a GPU and, by the documentation, does not work in batch Maya** [GEOM]. All joints must be inside the mesh, normals outwards [VOX] |
| **Bake Deformation to Skin Weights** | `bakeDeformer` | turns delta mush over a rigid bind into plain weights. Has max influences, prune, smooth, own clip [BAKE] | by default turns each joint 45° only, so overhead arms and deep knees are not in the sample; own clip is marked experimental [BAKE] |
| **Smooth Skin Weights** | menu | 2027 uses the Skin Tools method by default [ST] | refused while layers exist |
| **Proximity wrap** | bind option | clothes over a body [BIND] | a deformer; must be baked for a game (inference) |
| **Dual quaternion** | skin method, can be blended per vertex | roll without twist joints [BIND] | bulges in bends; engines mostly use linear (Auto-Rig Pro says so for its export [ARP]) |

**Tested on 25 December 2026 in a windowless Maya:** heat map and geodesic voxel fail (no OpenGL buffer), closest distance, closest in hierarchy, delta mush and `bakeDeformer` work.

### 4.2 Skin Tools (ngSkinTools 2)

- Autodesk bought it. **Maya 2027 ships it as Skin Tools** [ST-NEW]. The plug-in for older versions is free since May 2025 [NG]. It sits in Maya's `plug-ins/ngSkinTools`; its module file says 2.3, the code inside says 2.5.
- **Scripts can drive it.** `ngSkinTools2.api` has layers, masks, weights in and out, closest-joint fill, flood with smooth and sharpen, limits per vertex, mirror in any pose, copy to another mesh, JSON files [ST-API].
- The old "relax" is gone; a flood in smooth mode took its place.
- **Trap 1.** While layers exist, Maya refuses its own mirror, hammer, max influences, smooth, paste, move weights, weight maps, substitute geometry and classic paint [ST-COMPAT]. A tool that edits weights must bake or delete the layers first.
- **Trap 2.** The module file is bound to three UI languages (English, Japanese, Chinese). Another language setting may not load it (inference from the file).
- **Not tested:** the API without a window. One of its files imports the UI library.

### 4.3 Everything else

| Tool | Script | Licence and price | Start quality | What people complain about |
|---|---|---|---|---|
| **AdvancedSkeleton** (Maya) | MEL inside | free for non-commercial use; paid for commercial, one studio licence [ADV] | rig builder with skin helpers; quality of its weights **not confirmed** | trouble with new MetaHumans [R-1] |
| **MetaHuman for Maya** | Pose Editor | Epic terms, **not confirmed** in detail | ready weights, 44 driver joints, 72 solvers, 215 poses, about 234 corrective joints [MH-1103] | changing joints breaks compatibility [MH-BODY] |
| **Unreal, Skin mode** | Python `SkinWeightModifier`: get and set per vertex, prune, cap, normalise. No mirror or relax there [UE-PY] | Unreal licence | binds by distance or geodesic voxel; relax, mirror, prune in the editor [UE] | – |
| **Unreal ML Deformer** | yes | Unreal licence | near-simulation quality | needs thousands of simulated poses [ML] |
| **Blender automatic weights** | yes, no window needed | GPL, part of Blender | good on closed meshes and fingers [VHD] | fails with "failed to find solution" on open meshes [VHD] |
| **Voxel Heat Diffuse** (Blender) | add-on | $30 for one user; Python part GPL, the program itself is not [VHD] | good on many-piece bodies; weaker on fingers, so version 5.1 merges both methods [VHD] | detail costs time and memory |
| **Auto-Rig Pro** (Blender) | add-on | $50, GPL; a $25 version exists [ARP] | wants closed meshes; **has half-turn "fan" helpers and several twist bones for engines** [ARP] | – |
| **Volume Weight Tool** (Blender) | add-on | $15, GPL [VOL] | shapes around bones; its **joint blend has two widths, a curve and a shifted centre**. The best written design of a "blend this joint" command that I found | its page calls it a base, not finished weights |
| **AccuRIG 2** | no scripts found | free, Windows, needs an account [ACC] | body and fingers, simple bodies | FBX unusable in Blender for one user in 2022 [ACC-F] |
| **Mixamo** | no | free with an Adobe account; exact terms **not confirmed** (page refused) | quick, two-legged only | bad groin [MIX]; hands with 2–3 fingers (search summary only) |
| **rig-worker** | MCP | MIT [RIG] | voxel + bone heat; 97.6 % same main bone as Blender | no smoothing, no undo |
| **UniRig, SkinTokens, Puppeteer** | yes, GPU | MIT for UniRig, Apache for Puppeteer (second-hand [WH]) | skeleton + weights by a neural net | three of four change the mesh they are given [AGF] |

**Best start by evidence:** no public side-by-side test of armpits and groins was found: **not confirmed**. People's words favour voxel for the body plus heat for fingers [VHD].

---

## 5. Agents and skinning

### 5.1 What is published

| Work | What it shows |
|---|---|
| **BlenderArena** [BA], December 2026 | Seven models, 202 jobs, 30 of them rigging and skinning. Best score 83.9 of 100 for rigging, 89.0 for binding weights. **Finding bad deformation in a finished character: best only 59.6.** Agents miss secondary faults away from the posed joint. |
| ″ | Where the feedback was a number with a direction (coverage, deformation in a pose), more rounds went together with better results. Pictures alone changed the average by less than the error margin and cost 23–44 % more tokens. |
| ″ | Typical failures: 669 of 18,748 vertices tied only to face bones; a bone filter forgotten, 576 vertices without weight. Both are simple checks. |
| **3AGameFactory-Motion** [AGF], November 2026 | The agent writes joints as a program; a fixed tool makes weights by distance, smoothed inside a limit along the surface, then bends every joint to check. Test number: each joint ±30° on each axis, 99th percentile of edge length change. |
| **WorldSmith** [WS], November 2026 | Calls SkinTokens and Puppeteer as tools; no weight repair. |
| **maya-mcp by mattiaburati** [MMCP] | **The closest thing to our goal, and it is for Maya.** MIT. `rig_checks.stress` gives stretch, compression, area change, normal change, volume change, uneven area and self contact per pose, with PASS / WARNING / FAIL and links to pictures. Also a local weight relax, side compare, copy, an edit limited to named vertices, and ngSkinTools2 layers. **Needs Maya with a window.** Its limits are called examples, not production values. The newest version is a release candidate. |
| **GG_MayaMCP** [GG] | MIT, six skin tools: bind, unbind, list, get, set, copy. No deformation check. |
| **Lida skills** [LIDA] | Agent skill for Blender. Joint check with distance ratios, pose check with stretched edges, a half-turn helper builder, a smoother that works only around bad edges and counts again. The licence is not a standard one: read it before taking anything. |
| **rig-worker** [RIG] | `qa` returns hot spots together with the region to repair. |
| **MetaHumanForBlender** [MH-130] | Runs 214 body poses in about 5 s. A pose is broken only if it is 1.5 times worse than **the same pose of a reference**. Without a reference, Epic's own face "breaks" in 645 of 785 poses. |
| **deepbuild** [DEEP] | A proposal of a rig audit with limits. Not built yet. |
| **Skill by EL4CTEO** [EL4] | Rules and stress poses for Blender; the check is by eye. |

So the answer to "did anybody give an agent numbers about deformation" is **yes, since autumn 2026**: maya-mcp, Lida, rig-worker. I found **no published test** that says how much those numbers improve armpits or knees.

### 5.2 What they lack

- Nobody ties a number to a **body part and a cause** ("underarm: upper arm owns 0.6, should be chest"). They list edges.
- Nobody writes down the craft of part 1 as targets per loop.
- None of the Maya servers reports helper joints or proposes them.
- Limits are examples. There is no agreed "good" value.

### 5.3 Numbers worth measuring

| Number | Limit seen | From |
|---|---|---|
| Distance to the joint centre, bent ÷ rest, 5th percentile | below 0.7 is a warning; with a helper 0.86 is reachable at 130° | [LIDA] |
| Section of the limb, bent ÷ rest | 0.6–1.2 | [DEEP] |
| Edge length, bent ÷ rest | outside 0.5–1.6 | [LIDA] |
| Face turned against its neighbours | more than 120° | [DEEP] |
| Weight step along one edge near a joint | more than 0.5 | [DEEP] |
| Left against right | 0.05; another tool 0.02 | [DEEP] [VOL] |
| Lone peak of one bone | 0.35 | [VOL] |
| 99th percentile of edge change at ±30° | compare only | [AGF] |
| Same pose of a reference or of the version before | 1.5 times worse | [MH-130] |

The last row matters most. A fixed limit cries wolf at places that fold by design.

### 5.4 Small tools an agent needs (my proposal)

1. **`rom`**: put the test poses of 3.1 on any biped as a clip, by joint role, and take it away again.
2. **`skin check`**: play the clip, give numbers per body part, worst first, with the bones that own the bad vertices. Compare with the version before.
3. **`skin joint`**: blend one joint. Two widths (parent side, child side), curve, centre shift by direction, front and back apart. The model is the joint blend in [VOL].
4. **`skin block`**: 1.0 per bone by region. Then a report of vertices whose owner is far away or on the wrong limb.
5. **`skin smooth`**: only named vertices, only named bones, measured before and after; refuse the change if another pose got worse.
6. **`skin helper`**: add a twist, half-turn or surface helper, and give it weight taken from its two neighbours only on the outer side.
7. **A sheet**: one row per hard place, bind and worst pose side by side, weights and shaded, same camera each time.
