# Commands

Every command of `bmaya`. `bmaya COMMAND --help` explains each one with examples, and the topic pages in this folder go into detail.

| Command | What it does |
|---|---|
| `bmaya scene [-q QUERY] [-t TYPE\|--materials] [-n LIMIT]` | File, unit, up axis, fps, frame range, selection, nodes. `--materials` lists materials instead: colour as on screen and as stored, texture file and whether it is found, where each is assigned, how many are unused. |
| `bmaya object NAME` | One node: transform, bounding box, mesh counts, UV sets, materials, history, keys; `drivers` (constraints, driven keys, connections, node networks and what they read); a mesh's `deformers` in order, with blend shape targets, weights and their drivers. |
| `bmaya exec [CODE] [-f FILE]` | Runs Python in Maya with `cmds`, `mel`, `om`, `np` (numpy) and the `bm` helpers loaded (points, matrices, turns, topology, mirror twins, closest points, linear skinning as numpy arrays in the scene unit; `bm.material` from a colour as it looks on screen). Assign to `result` to return data. One undo step per call. Code also comes from stdin. |
| `bmaya batch [-f STEPS]` | Runs one bmaya command per line in order in one call (build, export, pictures), each printing its own line of JSON as it ends. Every line is checked before the first runs; the first failure stops the batch with its exit code and names the lines not run. `--wait` is the time for the whole batch. Steps also come from stdin. |
| `bmaya shot [-o FILE] [--camera C\|"at=X,Y,Z to=X,Y,Z fov=DEG\|width=W"] [--frames 1,12,24\|0:30:2\|--clip NAME] [--size N] [--aspect W:H] [--light unlit\|soft\|scene] [--trail A,B] [--fit A,B] [--only A,B]` | Writes a PNG of the viewport and prints its path. `--only` hides the geometry not under the named nodes for this shot. The reply's `camera` is the camera that took it: position, rotation, target, fov or width, near, far. `--camera` with `at=` and `to=` shoots from a place through a temporary camera (horizontal `fov`, or `width` for orthographic). `--frames` makes a contact sheet (a range is thinned to 12 tiles), `--aspect` sets the frame shape, `--light` the lighting for this shot, `--trail` draws node paths with a dot per frame, `--fit` frames nodes on every frame without moving the camera. |
| `bmaya playblast OUT.gif\|OUT.mp4\|DIR [--frames\|--clip] [--camera C] [--fit A,B] [--only A,B]` | Renders every frame and joins them into a GIF or MP4 with ffmpeg (PNG frames without it). For people to watch. |
| `bmaya views [NAME ...] [-o FILE] [--views front,right,top,persp\|all] [--style parts\|silhouette\|xray\|materials\|weights\|influence\|shaded] [--joint J] [--section x\|y=12.5] [--no-wire] [--size N] [--compare OTHER\|mark] [--row STATE ...\|--frames\|--clip] [--fit A,B]` | Draws a model from several sides in one PNG: a color per mesh, edges on top, width and height on the straight-on views. `silhouette` for the shape, `xray` and `--section` for what is inside, `weights --joint J` and `influence` for skin weights, `shaded` for Maya's own render. `--compare` puts another mesh, or the mesh before an edit, beside it with both silhouettes overlaid. `--row` (a state per row) or `--frames` (a frame per row) stacks rows framed alike; `--fit` frames the views on a joint's part of the mesh or on nodes. |
| `bmaya audit [NAME ...] [--symmetry x\|y\|z]` | Game-readiness check: counts, faces by kind, size, n-gons, non-manifold geometry, flipped or inward normals, UVs and their overlaps, materials, history, transforms, stray and instanced shapes, the opposite flag, skin weights, mirror symmetry. |
| `bmaya diff NAME [--mark] [--against OTHER] [--zone ZONE] [-o FILE] [--views A,B] [--size N]` | What an edit changed in a mesh: counts, size, area, volume, moved vertices and where they are. `--zone` splits the moves into a part of the mesh and the rest. `-o` draws each vertex colored by how far it moved. |
| `bmaya topo NAME [--ids] [--gap G] [-o FILE [--tubes A,B]]` | Edge flow: shells, valence, closed edge loops around tubes, the tubes, and joint places in the middle of each run of close loops. `-o` draws them over the mesh. |
| `bmaya uv NAME [--texture PNG] [--against MESH\|FILE] [-o FILE] \| --bake position,normal -o DIR` | UV layout: shells, texel density, coverage, overlaps, stretch, padding, a layout hash, textures, whether each texture fits the layout; a picture of the layout over the textures; position and normal maps baked into UV space. |
| `bmaya remesh NAME [--to tris --edge L \| --to quads --faces N]` | Rebuilds the topology: even triangles, or quads with Maya's Retopologize. |
| `bmaya reduce NAME --tris N \| --percent P [--keep-uvs] [--keep-borders] [--keep-hard-edges] [--keep-quads]` | Lowers the triangle count and keeps the shape. |
| `bmaya cleanup NAME [--merge DIST] [--ngons]` | Merges vertices on the same spot, removes bad faces and edges, conforms the normals and turns them outward. |
| `bmaya ao [NAME ...] [--by A,B] [--reach L] [--rays N] [--set NAME] [--limit N]` | Ambient occlusion baked into a color set, a value per vertex and hard edge side, with the values' range and the time it took; warns when faces are too large for the reach. One undo step. |
| `bmaya clip [NAME] [--add A:B\|N] [--set A:B\|N] [--remove [--keys]] [--node N] [--gap G]` | Clips: Game Exporter rows and bookmarks together, with what is off (ranges that differ, overlaps, rows not exported, clips without keys, keys of removed clips); adds, moves and removes a clip's row and bookmark in one undo step. |
| `bmaya anim [NAME] [--plot -o FILE]` | Clips (Game Exporter, time slider bookmarks), curves, key ranges, fps, skeletons, skin clusters. `--plot` draws the node's curves as a PNG, like the Graph Editor. |
| `bmaya skin [NAME ...] [--max N] [--verts SPEC]` | Skin report: influences and their vertex counts, the most per vertex, unused influences, bind pose, issues (over the influence limit, unnormalized, unweighted, dual quaternion). |
| `bmaya skin NAME --save FILE \| --load FILE [--rename MAP] \| --copy-from SRC [--mirror AXIS] [--prune [MIN]] [--max N] [--normalize]` | Weights to and from a JSON file of `{joint: weight}` per vertex, copied from another mesh by closest point, mirrored with left/right joint pairs, pruned, capped, normalized. One undo step; binds a mesh that has no skin. |
| `bmaya skin NAME ... --rebind [--keep-shape]` | Makes the current pose the bind pose; the mesh keeps the shape it shows (or its bound shape with `--keep-shape`). |
| `bmaya bones [ROOT ...] [--axes] [--against FILE [--rename MAP]]` | Skeleton report at the bind pose: positions, lengths, jointOrient, aim axis, left/right twins and whether they mirror, duplicate names, transforms between joints, unweighted joints. `--against` compares it with an FBX, GLB or glTF skeleton. |
| `bmaya bones ROOT --orient keep\|world\|xy\|=-zy [--up AXIS]` | New joint axes, or `keep` to move a rest turn out of rotate into jointOrient with the axes as they are; joints kept in place, skins compensated so meshes do not move. |
| `bmaya pose ROOT --bind` | Puts the skeleton at the pose its meshes were bound in. |
| `bmaya mirror NAME [--axis x\|x=POS] [--name NEW]` | The other side of a mesh across a world plane, right side out; a skinned mesh brings its twin joints and its weights. A joint mirrors its chain. |
| `bmaya transfer SOURCE TARGET [--targets A,B] [--follow]` | Blend shape targets carried to a mesh of any topology by closest point on the source's base surface; `--follow` drives the new weights by the source's. One undo step. |
| `bmaya rig [ROOT]` | A rig's controls: keyable and driven attributes, values, limits, rotate order, keys, IK handles, constraints, ik/fk switches, character sets. |
| `bmaya motion [NAME ...] [--frames 0:30\|--clip NAME] [--loop] [--contacts A,B] [--values] [--attrs A,B]` | Checks motion frame by frame: pops, flips, foot slide, sinking, loop seam, Euler jumps, keys off frames or outside clips. Reports measurements, and values per frame on request. |
| `bmaya export FILE.fbx [NAME ...] [--preset unity\|unreal\|godot] [--selection] [--animation] [--clip NAME] [--with NODE.ATTR=VALUE]` | FBX export with an engine preset. Names right after FILE export those nodes, `--selection` the selected ones, neither the whole scene; `--with` holds a value only while the file is written (a prop at the origin). `--clip` bakes one clip's frames into its own take. Meshes that would come out empty or inside out stop it; the written file is read back and what it lacks is listed in `issues`. |
| `bmaya export FILE.glb\|FILE.gltf [NAME ...] [--selection] [--with NODE.ATTR=VALUE] [--animation] [--clip NAME] [--clips]` | glTF export through [maya-glb-io](https://github.com/Snuux/maya-glb-io) (optional, `bmaya install --gltf`): Y-up, metres, skin, morphs, every moving node sampled per frame, redundant keys left out, glTF names of imported nodes written back. `--clips` puts every clip in the one file as a named animation. Read back and checked like FBX. |
| `bmaya export --game-exporter [NODE] [--clip NAME] [--copy-textures]` | Exports the way the scene's Game Exporter nodes are set up: their paths, sets and presets, a file per clip with one take each, every file checked. |
| `bmaya inspect FILE [--axes] [--limit N]` | Reads an FBX, GLB or glTF file without Maya: unit, up axis, fps, meshes with counts, distinct vertices, flat-shaded triangles, UV and colour sets, materials and skin, the skeleton with bind positions, takes with frame ranges, textures and whether they are found. |
| `bmaya file new\|open\|save\|import [PATH] [--force]` | Scene files. |
| `bmaya file status` | What changed since the scene was opened or saved: nodes added, deleted, renamed and changed, settings, and the bmaya commands that edited. |
| `bmaya undo [STEPS] [--force]` | Undoes your own last steps, never another client's. |
| `bmaya wait [--wait N]` | Waits up to N seconds (default 100) for your command that outran its reply (exit code 3) and prints its result or error as that command would have; exit code 3 again while it still runs. `--wait N` on any command makes that call wait up to N seconds for a long command instead of answering with code 3 after 50. |
| `bmaya sessions`, `bmaya use ID` | Lists the running Mayas, picks the one to talk to. |
| `bmaya start [--gui] [--scene FILE]`, `bmaya stop [ID]` | Starts a Maya, stops one that runs without a window. |
| `bmaya guide [TOPIC]` | Prints the manual for agents: the core without a topic; `look`, `code`, `model`, `uv`, `skin`, `bones`, `anim`, `export`, `sessions`, `blender` for one area; `all` for everything. |
| `bmaya logs [--session PID] [--tail N] [--crashes] [--stats] [--code N]` | The command journal of a Maya, its crashes, `--stats` (every command counted with failures, median time, clients and top errors), or `--code N`, the whole script of the Nth latest `exec`. |
| `bmaya install`, `uninstall`, `doctor`, `logs`, `demo` | Maya module, health check, command journal, demo. `install --gltf` adds the glTF library, `install --draco` also its Draco decoder. |

## Zones

`views --fit`, `diff --zone` and `bm.zone` in `exec` name part of a mesh with one string: a joint (`thigh_l`, the vertices it and the joints below it move by half or more; `thigh_l=0.2` for another share), vertex numbers (`vtx:0:20,45`), a ball around a node (`near:knee_l:5`, radius in scene units), or several joined with `+`. A zone that holds no vertex of the mesh is refused. `diff --zone` adds `zone` with `verts`, `moved`, `max_move`, `moved_box` inside it and the same under `outside` for the rest.

## Held state

The reports `object`, `shot`, `views`, `audit`, `diff`, `topo`, `uv` and `skin` take `--at FRAME` and `--with NODE.ATTR=VALUE`, repeatable; `playblast` and `motion` take `--with`. The command runs at that frame with those values held, then the time and every value go back, with whatever else Maya changed on that node because of them (a shadow switch that clears another), nothing is recorded for undo and a saved scene stays unmodified. A value is a number, three numbers for a vector (`hips.t=0,10,0`), `on`/`off`, or an enum option by name. A keyed channel is held by taking its curve off for the command and putting it back after, so the value lasts through the frames a shot or a playblast steps through. Locked channels, channels driven by anything but keys, and `--at` together with `--frames` or `--clip` are refused. The result has `state`: `at`, and `set` with each plug as `[was, held]`. Edits refuse both flags.

## Output and exit codes

Results go to stdout as one line of JSON, errors to stderr as `error: ...` and `hint: ...`.

| Exit code | Meaning |
|---|---|
| 0 | Done. |
| 1 | Failed. stderr says why and what to do next. |
| 2 | Bad arguments. |
| 3 | Not ready: Maya is starting, or still busy with a command already sent. Wait; do not send it again. |
