---
id: doc-5
title: 'Skinning: methods, code and licences'
created_date: '2026-12-25T13:16:33Z'
labels:
  - skin
---
Web research, 25 December 2026. Papers, code, licences and quality measures for skin weights on an existing mesh and skeleton.

How to read this:

- Nothing here was run or timed by me. Every number comes from the source linked next to it, on that source's data and hardware.
- "Abstract only" means I could not open the full text. "Not confirmed" means I looked and did not find proof.
- "My inference" marks my own reasoning, not a claim from a source.
- Weight error (L1) is normalised differently from paper to paper. Compare numbers only inside one paper.

## 0. Short answer

1. No single method solves armpits, groin and elbows. The papers agree on a chain: a decent first guess that respects the inside of the body, then an optimisation that looks at bent poses, then extra joints or shapes for what LBS cannot do.
2. Maya's Geodesic Voxel bind is not available without a window. Autodesk's docs for [2024](https://help.autodesk.com/cloudhelp/2024/ENU/Maya-Tech-Docs/CommandsPython/geomBind.html) and [2026](https://help.autodesk.com/cloudhelp/2026/ENU/Maya-Tech-Docs/CommandsPython/geomBind.html) say `geomBind` uses the GPU and is not supported in batch mode. A windowless agent is left with closest distance and closest in hierarchy: heat map failed there too in our test. This may be a large part of why agent skins look poor (my inference).
3. Both missing pieces can be written in numpy and scipy: a volume-aware first guess (geodesic cut-cell graph, Aug 2026) and an as-rigid-as-possible (ARAP) weight optimiser over sample poses (Thiery and Eisemann, 2018).
4. Before either, build the measurement. Without a pose probe with numbers per zone, neither we nor an agent can tell better from worse.
5. Neural skinning for a skeleton we supply is real now (SkinTokens, UniRig, both MIT code) and fits 8 GB. It breaks on rigs with many extra joints, so it is an optional second candidate, not the base.

## 1. Comparison table

### 1a. Geometry methods

| Method | Input → output | Code, licence | numpy/scipy? | GPU? | Good at | Bad at |
|---|---|---|---|---|---|---|
| Closest distance, closest in hierarchy | mesh + joints → weights | built into Maya | yes | no | always gives something | ignores the body's shape: arm pulls ribs, thigh pulls thigh |
| Bone heat (Pinocchio, 2007) | closed mesh + bones → smooth weights | paper; code LGPL (not confirmed first-hand); Maya "heat map" | yes, one sparse solve | no | smooth, sums to 1 by itself, fast | hips and shoulders by its authors' own words; open, crossing or multi-shell meshes |
| Geodesic voxel (2013) | any mesh + joints inside it → weights | built into Maya, **window only** | yes, own version | Maya's needs one | broken meshes, several shells | coarse voxels glue fingers, armpit and groin; joints must be inside |
| **Geodesic cut-cell (Aug 2026)** | mesh + bones → weights | paper only, no code | **yes** (rays, winding number, Dijkstra) | no | beats voxel at a quarter of the resolution | needs mostly consistent normals and a mostly closed body |
| Bounded biharmonic weights, BBW (2011) | tetrahedral mesh + bones → weights | libigl, MPL-2.0, Windows wheels; TetGen part is copyleft | not alone | no | smooth and local | tetrahedral meshing fails on game meshes; heel and shoulder; pruning to 4 tears |
| Quasi-harmonic weights (2021) | tetrahedral mesh → weights | [qhw-code](https://github.com/wangyu9/qhw-code), MIT, C++ | partly | no | much faster than BBW | still a tetrahedral mesh |
| Robust biharmonic (2024 to 2025) | any triangles → weights | no public code found | no | yes, ray tracing cores | open and dirty meshes | visible artifacts at bent fingers |
| **Weight inpainting transfer (2023)** | body with good weights + clothes → clothes weights | [original](https://github.com/rin-23/RobustSkinWeightsTransferCode) and [Maya port](https://github.com/yamahigashi/MayaTransferInpaintWeights), both MIT | **yes** | no | clothes over a body, repairing a marked area | loose buttons and panels |

### 1b. Methods that look at bent poses

| Method | Input → output | Code, licence | numpy/scipy? | GPU? | Good at | Bad at |
|---|---|---|---|---|---|---|
| **ARAP weight optimisation (Thiery, Eisemann 2018)** | mesh + skeleton + poses → LBS weights | no code; patents listed as expired | **yes** | no | made for LBS; dirty meshes, several shells | needs fixed anchors; twist stays |
| Elasticity-inspired (Kavan, Sorkine 2012) | voxel volume + skeleton → weights | no code | yes | no | heel, shoulder; few poses are enough | full quality needs its own runtime skinning |
| SkinCells (Meta, 2025 to 2026) | mesh + skeleton + joint limits → 4 weights | no official code | hard (Adam, PyTorch) | about 1 min on RTX A6000 | 40 of 40 characters worked; sparse by design | parts that touch at rest |
| Pose-interpolation smoothness, PIS (2026) | existing weights → better weights | [PIS](https://github.com/Fugtemypt123/PIS), MIT, PyTorch | portable in principle | optional | polishing after any method | can win by moving less; see 3.4 |
| Laplacian smoothing of weights | weights → smoother weights | trivial | yes | no | surprisingly strong baseline | blurs across the armpit if not limited |
| Maya `bakeDeformer` | any deformer (Delta Mush) + poses → LBS weights | built into Maya | not needed | no | nothing to install | bakes Delta Mush's softness; quality on our meshes unknown |
| Dem Bones (EA) | target shapes, optional poses → weights and/or bones | [C++](https://github.com/electronicarts/dem-bones), BSD-3; [Python wheels](https://pypi.org/project/py-dem-bones/) | wheel needs only numpy | no | fitting to targets, helper joints | needs good target shapes first |

### 1c. Neural methods

| Method | Skins a skeleton we give? | Code / weights | Commercial use | Memory | Windows, 8 GB |
|---|---|---|---|---|---|
| **SkinTokens** (2026) | yes, `--use_skeleton` | yes / yes | MIT; one GPL subfolder | 14 GB by readme, 6 GB by a port | likely through ports |
| **UniRig** (2025) | yes, separate skin step | yes / yes | MIT; includes a GPL encoder | 8 GB by readme, about 3.4 GB by a user | a user did it on an RTX 5060 8 GB, with patches |
| Puppeteer (2025) | yes | yes / yes | **no**: needs PartField, non-commercial | 4.2 GB in evaluation | not confirmed |
| MagicArticulate (2025) | skinning part: not confirmed | skeleton part yes | Apache-2.0 | not confirmed | not confirmed |
| RigAnything (2025) | no, makes its own | yes / yes | **no**, research licence | not confirmed | not confirmed |
| Make-It-Animatable (2025) | no, fixed 52-bone Mixamo style | yes / yes | MIT; v2 uses a model not licensed for EU, UK, Korea | not confirmed | not confirmed |
| Anymate (2025) | not confirmed | yes / yes | **no licence file** | not confirmed | not confirmed |
| RigNet (2020) | yes | yes / yes | GPL-3.0 | not confirmed | old software stack |
| Neural Blend Shapes (2021) | no, fixed hierarchy | yes / yes | BSD-like text in the repo | not confirmed | not confirmed |
| SkinningNet (2022) | yes | [repo](https://github.com/imatge-upc/skinningnet) / not confirmed | MIT | not confirmed | not confirmed |
| ViP-Rig, FlowRig (2026) | yes | **only papers** as far as I found | n/a | n/a | n/a |

## 2. Geometry methods, notes

**Bone heat** ([paper](https://people.csail.mit.edu/ibaran/papers/2007-SIGGRAPH-Pinocchio.pdf)). For each bone it solves heat balance on the surface: `(-Laplacian + H) w = H p`. `H` is `1/d²` to the nearest bone, or 0 when the straight line to that bone leaves the body. One matrix factorisation serves all bones. Attachment took 1.8 s on average on 2007 hardware. It assumes a closed connected volume. The authors name hips and the shoulder and neck region as weak spots. Useful to us as the smoothing half of a first guess.

**Geodesic voxel** (Dionne and de Lasa 2013; abstract only). Fills the body with voxels and measures bone distance through them. Autodesk [built it for](https://help.autodesk.com/cloudhelp/2017/ENU/Maya/files/GUID-5EFDB81B-E332-4D6C-B1BB-0B989AD2F2C7.htm) non-manifold, open, crossing and multi-part meshes, which its docs say often break heat map. All joints must be inside the volume and normals must point outward. Unreal's editor also offers a geodesic voxel bind (seen in search results only).

**Geodesic cut-cell** ([arXiv 2608.11272](https://arxiv.org/abs/2608.11272), no code). Shoots rays along a grid and cuts them exactly where they cross the mesh, so a thin gap between arm and ribs survives at low resolution. The generalised winding number decides what is inside. Dijkstra then runs from points on each bone.

- The graph builds in 0.009 to 0.138 s on the CPU; resolution 64 beats voxels at 256.
- It also improves other methods. Weight error on UniRig falls from 0.747 to 0.386, and its 30-degree bend error from 21.25 to 10.91.
- Vertices the graph cannot reach fall back to plain distance.
- Side finding: 660 of 1,997 Articulation-XL 2.0 test models nearly duplicate training ones, so published neural scores on that set are flattering.

**BBW** ([project](https://igl.ethz.ch/projects/bbw/)). Good theory, wrong input for us. SkinCells reports 4 failures in 40 characters with Houdini's version. The PIS authors got usable results on only 6 of 98 models with TetGen and libigl.

**Weight inpainting** (Abdrashitov and others, Epic, SIGGRAPH Asia 2023). Copies weights only where the match is trustworthy: closest point within 5% of the bounding-box diagonal and normals within 35 degrees. It fills all other vertices with one sparse solve that keeps the result smooth. Small negatives (not below -0.03) are clamped. The authors advise extra smoothing at armpits and crotch. Two uses for us:

- clothes over a body;
- repair: mark a bad armpit as unknown and refill it from its good surroundings (my inference that this works well on a body; the maths is the same).

**Voxel Heat Diffuse** is a commercial Blender add-on, weak at fingers by its vendor's page (search results only).

## 3. Methods that look at bent poses, notes

### 3.1 ARAP weight optimisation: best fit for us

Thiery and Eisemann, "ARAPLBS", Computer Graphics Forum 2018, [doi 10.1111/cgf.13161](https://doi.org/10.1111/cgf.13161). The paper itself would not open. I read the details in the patent texts [US10061871B2](https://patents.google.com/patent/US10061871B2/en) and [US9928663](https://patents.google.com/patent/US9928663B2/en).

- Bend the skeleton in about 80 random poses (swing about 60 degrees, twist about 10).
- Ask that every small patch of surface moves as rigidly as possible.
- With patch rotations fixed, the error is quadratic in the weights. So: small rotation fits per vertex, one sparse solve for the weights, repeat about 20 times.
- It handles holes, crossings and separate shells, which it links softly.
- Reported cost: 5 to 20 s to prepare, 0.5 to 3 s per iteration.
- It needs anchors. Without them, the most rigid answer is "tie everything to one bone".

Google Patents lists both patents as "Expired - Fee Related". Google calls that status an assumption, not a legal conclusion.

### 3.2 Elasticity-inspired deformers

[Kavan and Sorkine 2012](https://users.cs.utah.edu/~ladislav/kavan12elasticity/kavan12elasticity.html). Same idea in a voxel volume. Two lessons to copy:

- 4 swing and 2 twist poses per joint gave almost the same result as 32. We do not need hundreds of poses.
- Optimising weights directly beats "simulate nice shapes, then fit weights to them": the second way pinched and took longer.

Even with the best weights, LBS still collapses in twist. The paper's full quality needs its own runtime skinning.

### 3.3 SkinCells

[arXiv 2506.14714](https://arxiv.org/abs/2506.14714). Learns simple 3D cells per joint, so weights are sparse and local from the start. The loss is smoothness taken from Delta Mush over random poses, plus a term that keeps weights near their bones. No official code found. An independent re-implementation sits in the PIS repo.

### 3.4 PIS, and a warning about its numbers

[arXiv 2612.10443](https://arxiv.org/abs/2612.10443). Refines existing weights so that the middle pose looks like the average of its neighbours. On UniRig weights it reports 35 to 43% better "fragility", ARAP and area scores.

- **Plain Laplacian smoothing alone** cut fragility by 46.8% and ARAP by 51.1% on the 10 ablation models. Any optimiser we write must beat that.
- Error against artist weights did not change while deformation improved, so L1 to an artist is not a good single judge.
- I read the released metric code. Its "ARAP energy" compares posed edges with their **rest directions**, so it also punishes ordinary rotation. So a skin that moves less can score better. The authors did check motion separately: 88 of 98 models stayed within 5% of the original amplitude. Do not copy that metric; use the rotation-free ones in section 6.

### 3.5 Fitting to targets

- **Maya `bakeDeformer`** ([command](https://help.autodesk.com/cloudhelp/2025/ENU/Maya-Tech-Docs/CommandsPython/bakeDeformer.html)) learns LBS weights that imitate another deformer over a range of motion. Autodesk itself suggests rigid bind plus Delta Mush plus bake as a quick way to default weights. It costs one script to try. It runs without a window (tested 25 December 2026).
- **Dem Bones** solves weights, bones or both. In [py-dem-bones](https://github.com/loonghao/py-dem-bones) 0.13.1 (third party, Windows wheels for Python 3.8 to 3.12) the simple `solve_skinning` call takes no fixed bone poses. The low-level class does expose `set_transformations` and `computeWeights`, so weights-only looks possible; I did not run it.
- **Compressed Skinning** (Meta 2024, [arXiv 2406.11597](https://arxiv.org/html/2406.11597v2)) is for faces: lower worst-case error than Dem Bones, but minutes to hours on a GPU against about a minute on the CPU.
- **dm2skin** ([repo](https://github.com/qeeji/dm2skin), Unlicense) is a small numpy/scipy script that fits weights to Delta Mush in Maya. Old, but readable as an example.
- **Direct Delta Mush** (2019) and its compression (2021) need a custom runtime. Abstracts only; no numbers confirmed.
- **Helper bones from examples** (Mukai 2015) and **helper-joint weight transfer** (Cao and Mukai 2024): abstracts only.

## 4. Neural methods, notes

**SkinTokens / TokenRig** ([repo](https://github.com/VAST-AI-Research/SkinTokens), [arXiv 2602.04805](https://arxiv.org/abs/2602.04805)). Best published skin error of the methods with free code: 0.0163 and 0.0150 against 0.0381 and 0.0297 for UniRig, on its own scale.

- Ports without the heavy dependencies exist: [ComfyUI-SkinTokens](https://github.com/Aero-Ex/ComfyUI-SkinTokens) (MIT) reports 6 to 8 s on a 6 GB laptop card. [skin-tokens.cpp](https://github.com/localai-org/skin-tokens.cpp) (Apache-2.0) runs on Vulkan or CPU; its users report 29 s on an RX 9070 XT and 146 s on a CPU under Windows 11.
- **Open defect** (issue 12): with twist bones, two-part shoulder blades, skirt or hair chains the weights come out scrambled. They are fine once the extra joints are removed. Joints must be listed depth first.
- Way round it (my inference): send a core skeleton of about 50 joints, then share the weights out to twist and helper joints ourselves.
- A later paper, TaskPart ([arXiv 2612.11164](https://arxiv.org/abs/2612.11164), no code), still finds 4.27% of the surface torn.

**UniRig** ([repo](https://github.com/VAST-AI-Research/UniRig)). Its skin step takes any skeleton file. One user's Windows setup (pull request 70) needed patches. Several users complain about its skin quality.

**Puppeteer** ([repo](https://github.com/Seed3D/Puppeteer)). Strong scores, but it depends on NVIDIA's PartField weights, which are non-commercial. Do not use it for shipped games.

**Training data.** The large sets are built from downloaded models. What that means for commercial use of the results is not settled by the repo licences, and I could not confirm it.

**Agents that skin.** [GameFactory-3A](https://github.com/OpenDCAI/GameFactory-3A) (Apache-2.0, [arXiv 2611.30013](https://arxiv.org/abs/2611.30013)) is the closest thing to our goal: an agent makes choices, a fixed numpy/scipy program does the maths and returns a report. What I read in its code and is worth borrowing:

- the agent may limit which bones a part or a drawn region can use;
- the agent may pin a few vertices with exact weights, and a sparse solve spreads them without ever crossing a forbidden bone;
- small loose pieces are bound rigidly by a vote;
- a "gate" along the surface stops weights jumping through the air;
- checks return named failures: weight jumps, volume loss in a bend, stretch, bleeding from an unrelated bone, torn-off islands, unused bones.

Its limits are set per project, not universal.

## 5. Beyond weights: what engines accept

| | Unreal | Unity | Godot |
|---|---|---|---|
| Influences per vertex | 4 or 8, up to [12](https://dev.epicgames.com/documentation/en-us/unreal-engine/skeletal-mesh-rendering-paths-in-unreal-engine) in unlimited mode | import [1 to 255](https://docs.unity.com/en-us/engine/current/script-reference/unityeditor/modelimporter/maxbonespervertex), slower above 4 | [4 or 8](https://docs.godotengine.org/en/latest/classes/class_mesh.html) |
| Twist joints | animation graph; Manny has them | [Twist Correction](https://docs.unity3d.com/Packages/com.unity.animation.rigging@1.3/manual/constraints/TwistCorrection.html) | `BoneTwistDisperser3D` (latest docs; first version not confirmed) |
| Helper joints driven by a pose | [Pose Driver](https://dev.epicgames.com/documentation/en-us/unreal-engine/pose-driver-in-unreal-engine) | own script or constraints | transform modifiers or own script |
| Corrective blend shapes | Pose Driver or [Twist Corrective](https://dev.epicgames.com/documentation/en-us/unreal-engine/animation-blueprint-twist-corrective-in-unreal-engine) curves | own script or a store asset | own script |
| Dual quaternion skinning | Epic sample graph only | nothing built in found (not confirmed) | community shader |

- **Travels everywhere:** weights, extra joints with baked animation, blend shapes with baked curves.
- **Does not travel:** Maya's own drivers. Forum users report joint-driven correctives not working after export, so the driver must be rebuilt in the engine or baked into the clip.
- **Dual quaternions** cure the twist collapse but bulge at bends. **Optimised centres of rotation** ([Disney 2016](https://studios.disneyresearch.com/2016/07/11/real-time-skeletal-skinning-with-optimized-centers-of-rotation__trashed/)) claims to cure both from the same inputs, but needs a custom shader. **Delta Mush at run time** also needs custom code.
- A half-rotation joint at elbow and knee is the common cheap fix for volume loss. I found descriptions, but no primary source with placement numbers.

## 6. Measuring quality without a reference

I found **no accepted standard limits**. The values below come from single projects. Ours should come from our own good hand-made skins.

| Measure | Definition | Values seen |
|---|---|---|
| Edge strain | posed length / rest length, worst of ratio and its inverse; report p95, p99, max | GameCrafter: no edge above 4 times |
| Face stretch and shear | singular values s1, s2 of each face's rest-to-posed map; `(s1-1)² + (s2-1)²`; does not react to plain rotation | none |
| Torn area | share of surface whose size changed more than 2 times either way | SkinTokens 4.27%, corrected 3.81% |
| Bend volume | volume, or cross-section, around a joint at 90 degrees against rest | [QtMeshEditor](https://github.com/fernandotonon/QtMeshEditor/issues/819): at least 0.9 at the elbow |
| Bleeding | weight on a bone far away by body and by hierarchy | the same project: artist 0.143, voxel 0.028, SkinTokens 0.076 |
| Islands | separate patches of one bone's area | GameFactory-3A: second patch of 30+ vertices and 25%+ |
| Weight jump | weight difference across an edge, 95th percentile | GameFactory-3A: up to 1.25 times the artist's |
| Motion kept | motion amplitude against the original weights or a rigid limb | PIS: within 5% on 88 of 98 models |
| Bend error to a reference | rotate each joint 30 degrees, compare vertices | cut-cell paper; needs a good skin |
| Left/right difference | weights and strain on mirrored vertices | none |

Two rules:

- Always pair a smoothness measure with "motion kept". Otherwise the best score goes to a skin that does not move.
- The artist's own bleeding score above is the highest of the three. Such measures point at places to look; they do not give a verdict.

## 7. What to build first, ranked

**1. A pose probe with numbers and pictures per zone.** Bend each joint through its real range (arm up and forward, elbow and knee to 120, hip flex and split, forearm and thigh twist). Report the section 6 measures for armpit, shoulder, elbow, groin, hip, knee, plus a sheet of the worst poses. Pure numpy. It is the "eyes" the agent lacks, and it is the judge for everything below. Set limits from existing good skins.

**2. Two free baselines, measured with the probe.** Limited Laplacian smoothing, and Maya `bakeDeformer` from Delta Mush. They may already beat today's skins, and they set the bar for item 4.

**3. A volume-aware first guess.** The cut-cell or a fine voxel graph with Dijkstra, then one heat-style smoothing solve. Replaces the bind Maya cannot do without a window. Add three controls for the agent: allowed bones per part, pinned vertices, rigid small pieces.

**4. The ARAP optimiser.** Surface version from 3.1, with 4 swing and 2 twist poses per joint, anchors on mid-bone rings, and only the marked zone free. This is the main cure for armpits, groin, elbows and knees. Hardest item: keeping it stable while cutting to 4 or 8 influences. Speed at 30k vertices in scipy is unknown and needs an early trial.

**5. Clothes and repair by weight inpainting.** One sparse solver, two commands: take weights from the body, refill a marked area.

**6. Twist joints first, then helper joints and corrective shapes.** No weights cure twist in LBS, so the tool should say "this needs a twist joint" rather than let an agent paint forever. Correctives come last because each engine needs its own driver.

**7. Optional neural candidate on a machine with a strong GPU.** SkinTokens through a port, on a core skeleton, outside the package. The probe picks the winner between it and item 3.

**Skip:** BBW and everything needing tetrahedra, Puppeteer and RigAnything (non-commercial), runtime Delta Mush, dual quaternions.

**Why this order.** Items 1 and 2 are cheap and tell us how bad things really are. Item 3 fixes gross errors; item 4 can only polish a sane start. Items 5 and 6 reuse the same solver and probe.

## 8. Open points

- Heat map and geodesic voxel both fail without a window, `bakeDeformer` works (tested 25 December 2026).
- Speed and memory of the ARAP solve at 30k vertices in scipy.
- SkinTokens on Windows with 8 GB: reported by others, not tried here.
- Not opened in full: the ARAPLBS, geodesic voxel, SSDR, Direct Delta Mush and helper-bone papers.
