# Export

`bmaya export` resets the FBX exporter and applies a preset. All presets use Y up, FBX 2020 (`FBX202000`), binary, tangents on.

| Preset | Up axis | Triangulate | Smoothing groups |
|---|---|---|---|
| `unity` (default) | Y | no | no |
| `unreal` | Y | yes | yes |
| `godot` | Y | no | no |

Unreal gets triangulation and smoothing groups so its tangent space matches a bake done on the exported triangles and the importer doesn't warn about smoothing. Unity and Godot triangulate on import, so quads are kept.

All presets export skins and blend shapes and skip cameras, lights, constraints and embedded textures. Hard edges are off. A mesh with Smooth Mesh Preview on goes out as its cage, not subdivided, through Game Exporter nodes too.

With `--animation` the exporter bakes at step 1 from `--start` to `--end`, or over the playback range when they are not given. Resampling is on, the constant key reducer is off. The baked frames go into one take, named after `--clip` or after the file (`walk.fbx` gets a take `walk`). Without that take of its own, Maya's take spans the playback range instead of the baked frames.

Units are not converted. `FBXExportConvertUnitString` has no effect in Maya 2027. A metre scene comes out in centimetres with a unit scale that keeps its size, so the engine sees the right size; `bmaya inspect` shows what the file declares, and `options.units` in the result shows the scene unit.

The path must end in `.fbx`. Missing folders are created, and the selection is restored after export.

Node names right after the file (`bmaya export out/bush.glb bush_a bush_b`) export those nodes with their children; `--selection` exports the selected ones; with neither, the whole scene goes. `--with NODE.ATTR=VALUE` holds a value only while the file is written and puts it back after, as it does for `shot`: `--with bush_a.t=0,0,0` writes a prop at the origin without moving it in the scene. The result lists the held values in `state`. Names and `--with` do not go with `--game-exporter`.


Both FBX and glTF exports list in `issues` what the file cannot carry: blend shape weights driven by Maya nodes (the targets are written, the driver is not), and, without `--animation`, joints that constraints, driven keys or node networks set (only their current pose is written). Drive those in the engine. `bmaya object NAME` shows each driver.

## Checks before writing

The meshes that go into the file are checked first:

| Problem | What happens |
|---|---|
| A mesh with no faces | Export refused. |
| The opposite flag over inside-out faces, left by freezing a negative scale | Export refused: Maya draws the mesh the right way, the file gets it inside out. `bmaya cleanup NAME` clears the flag and turns the faces out. |
| The opposite flag over faces stored the right way, unused intermediate shapes | Listed in `issues`; the file is written. |
| Several visible shapes on one transform, instanced shapes | FBX only, listed in `issues`: the FBX keeps one shape of the transform and writes a copy of the mesh for each instance. A glTF holds every shape, and instances share one mesh. |
| Locked normals, left by imports, combines and normal edits | Listed in `issues`: the file keeps them, with a vertex for each different normal at a corner (a combined hat: 2320 vertices instead of 855). Unlocking them (`polyNormalPerVertex -unFreezeNormal`) gives the shading back to soft and hard edges and can change the look: compare a picture before and after. |

`--ignore-checks` writes the file anyway and lists the problems in `issues`. `bmaya audit` reports the same problems.

## Checks after writing

The command line reads the written file back (the same reader as `bmaya inspect`) and compares it with what the scene meant to export:

- `written` lists each file with its size, mesh and joint counts and its takes.
- `issues` adds what is wrong in the file: meshes that are missing or came out empty, scene joints that are not there (also the joints a skin needs when Include Children is off), a take that is missing, covers other frames than asked, has no curves, or whose keys are baked at another frame rate than the scene's, and an fps or up axis that differs.
- Per mesh (in an FBX a transform with one visible shape; in a glTF all its visible shapes together), `issues` also names what the file changed: another number of triangles (a mesh written subdivided), another number of flat triangles than the scene's hard edges give (more than 1% of the triangles apart; edges smoothed or normals replaced), fewer materials than the faces use, and vertex colours the scene has and the file lacks. More materials in the file, other vertex counts and tangents are not issues. `bmaya inspect` counts the same way.

A file that was not rewritten (read-only, or open in another program) fails the export instead of passing as an old file. Without a window the first FBX export after a texture change can fail in a UI callback; bmaya tries once more and adds `retried: true`.

Maya's FBX plugin keeps baking at the frame rate of an earlier export in the same Maya: after a 24 fps scene, a 30 fps scene came out with keys 1/24 s apart. Only reloading the plugin clears it, and a reload also puts the exporter's own settings back to their defaults. So bmaya reloads only when the file it read back has keys between the file's frames: it reloads `fbxmaya`, exports that file once more and adds `reloaded: true`. `bmaya inspect` flags a file written some other way with this fault: its take gets `keys_fps`, and `issues` says the keys are baked at another rate than the file's.

## Game Exporter nodes

`bmaya export --game-exporter [NODE]` exports the way File > Game Exporter's Export button does, for every Game Exporter node in the scene or one of them:

- Each node's export path, file name, preset settings (`gameExp_SetFbxPropertiesWithAttributes`), set (all, selection or a selection set) and Include Children.
- Model nodes write one file. Clip nodes write a file per clip, `<file name><clip>.fbx`, each with one take covering exactly that clip; with "one file" and a file name, all clips go into that file as takes. A clip node set to one file but without a file name writes a file per clip, as a script exporter would, and says so in `issues`.
- `--clip NAME` exports only that clip. `--ignore-checks` works as above.
- `--copy-textures` copies the textures of a model's materials next to its FBX, only when the copy is missing or older, and points the file at the copies; the scene keeps its own paths and color spaces. Tiled (`<UDIM>`), missing, referenced and same-named textures are listed in `issues` and not copied.
- Skipped, with the reason in `skipped`: referenced nodes, Time Editor clips, Move To Origin, a file per root, an empty export path or set. Clips that are only time slider bookmarks, with no Game Exporter row, are listed there too (`clip`), unless a node is named.
- Each file is its own call to Maya, so a long list of clips never hits the 50-second limit. If Maya is still busy, the command exits with code 3 and names the files written before.

## Importing a file

`bmaya file import FILE` adds a `.ma`, `.mb`, `.fbx` or `.obj` file to the scene (glTF: see below) and lists its new top nodes in `imported`. Maya cannot undo it and forgets the steps before it; to go back, delete those nodes. It loads the FBX plug-in when needed. `--namespace NS` puts every node it brings under `NS:`; when the scene has `NS` already, also as a namespace left behind by locked nodes after `file new`, it takes `NS1`, `NS2`, as Maya does, and `namespace` in the result is the one used. For FBX this matters twice: Maya's FBX importer ignores the `-namespace` flag, and its default merge mode takes over nodes with the same names instead of adding new ones. With `--namespace`, bmaya imports the FBX into that namespace in add mode, then puts the current namespace and the import mode back. Without it, an FBX import behaves as Maya's own.

## Mesh data file

`bmaya export FILE.json [NAME ...]` writes the named meshes (all of them without names, `--selection` for the selected ones) as plain JSON, for work done in Python outside Maya. `bmaya file import FILE.json` makes the meshes; `bmaya file import FILE.json --onto MESH` writes the file's points and UVs into a mesh that has the same faces, and names the first difference when it has not.

| Field of `meshes[i]` | |
|---|---|
| `name`, `matrix` | the transform's name; its world matrix, 4x4 row by row: `world = [x y z 1] @ matrix` |
| `points` | object space, in `unit`; with `rest: true` as they are under the deformers |
| `faces` | a vertex list per face, numbered as in Maya |
| `uv_sets`, `uv_current` | per set `name`, `uvs`, and per face the UV ids of its corners (empty for a face without UVs) |
| `hard_edges` | pairs of vertices |
| `materials`, `face_materials` | `name` with `color` (on screen, 0 to 1) or `texture`; a material index per face, -1 for none |
| `blend_shapes` | per node `targets`: `name`, `weight`, `verts`, `offsets` in object space |

The top level has `format` (`bmaya-mesh`), `version`, `unit` and `up`. An import converts units; a new mesh is turned to the scene's up axis through its transform, `--onto` takes the points as they are. A material the scene already has under that name is used as it is, else a lambert is made. The whole file is checked before the scene is touched, and `bmaya undo` takes a load back.

Not in the file, and named in `issues` when a mesh has it: skin weights (`bmaya skin NAME --save`), deformers other than blend shapes, in-between targets, colour sets, locked normals and creases. Faces with holes are refused. A new mesh stands at the world root, and Maya numbers its edges anew.

## Reading a file

`bmaya inspect FILE` reads binary `.fbx` (7.1 and newer), `.glb` and `.gltf` without Maya: unit, up axis, fps, meshes with counts, UV sets, materials and skin, the skeleton with world positions at bind time (`--axes` adds each joint's axes), takes with frame ranges and curve counts, and textures with whether they are found by their path, relative to the file or next to it. Each mesh also has `distinct`, the vertices an engine makes (corners that differ in position, normal, UVs or colours; glTF tangents left out), `flat`, the triangles whose corners all share one normal as hard edges shade them (`normals: false` instead when the file has none), and `color_sets` when it has vertex colours. An FBX shares points, so `distinct` is at least `verts` there; a glTF whose `distinct` is more than 10% below `verts` repeats vertices instead of sharing them, which an engine keeps. `issues` lists empty meshes, unweighted vertices, such repeated glTF vertices, joint names used twice, keys baked between the file's frames and missing textures. A glTF stores no frame rate: `fps` there is read from the spacing of the keys (`fps_from: keys`), so a file with only a few keys left after reduction can show a lower rate and fewer frames than the scene had; the seconds are right. The check after `bmaya export` uses the scene's rate.

## glTF

`bmaya export FILE.glb` or `FILE.gltf` writes glTF 2.0 through [maya-glb-io](https://github.com/Snuux/maya-glb-io), an optional pure-Python library. It is a fork of [annomodtutorials/maya-glb-io](https://github.com/annomodtutorials/maya-glb-io) (MIT) with fixes for skinned export, units and constraint-driven animation, names kept across import and export, skinned Draco meshes and key reduction.

The file holds the scene as it is: materials assigned to faces, hard and soft edges, locked normals, the current colour set as `COLOR_0`, every shape of a transform, and instances as one shared mesh. Vertices are shared where position, normal, UVs and colour agree, and no tangents are written: engines compute their own. A material colour is written as it looks in Maya: it is converted from the scene's rendering space (ACEScg in a new scene) to the linear Rec.709 that glTF wants, and back on import. An FBX holds the stored value instead.

bmaya passes every option of the library, so what Maya's glTF option window has saved changes nothing. Normal maps are written as they are, which glTF reads as OpenGL (green up); `options.normal_maps` in the result says so. Flip the green channel of a DirectX map before the export.

The library is not installed with bmaya. Install it once:

```bash
bmaya install --gltf
```

That downloads the release bmaya pins, checks its SHA-256 and installs it as the Maya module `maya_glb_io`, next to the bmaya module. It installs only the library: `bmaya install` is still what copies the bridge into a Maya you open yourself. Everything but glTF works without it; `.glb` and `.gltf` export and import stop with a hint to run this command. `bmaya doctor` says whether the library is there and whether it is the pinned release. After updating bmaya, run `bmaya install --gltf` again if `doctor` reports an older one, then restart Maya: a running Maya keeps the version it loaded. `bmaya uninstall --gltf` removes it.

Files compressed with Draco (common on Sketchfab and in web exports) need a decoder, the compiled [DracoPy](https://pypi.org/project/DracoPy/) wheel:

```bash
bmaya install --draco
```

That does what `--gltf` does and then has Maya's own Python `pip install` the decoder into the module's `draco` folder, one subfolder per Python version, so nothing lands in Maya's site-packages and `bmaya uninstall --gltf` takes it away too. It needs a Maya installation (`BMAYA_MAYA` picks one) and PyPI. A later `bmaya install --gltf` keeps the decoder. Without it, importing a Draco file stops with a hint to run this command; `bmaya doctor` says whether it is there. A running Maya picks the decoder up without a restart.

bmaya imports the package directly and never loads its plug-in, which would add a menu and check GitHub for updates. It also sets `MAYA_GLB_IO_OFFLINE=1`, so a Draco file never starts a `pip install` on its own.

| | glTF |
|---|---|
| Up axis | Y. A Z-up scene is not turned; `issues` says so. |
| Unit | Metres, whatever the scene unit. |
| Textures | Embedded in `.glb`; copied next to `.gltf` and referenced by name. |
| Skins, morph targets | Written. A skinned mesh is written where it was bound. One moved since, itself or a group above it, comes out there and not where Maya shows it; `issues` names it with the way to fix it. |
| Animation | Every exported node sampled at each whole frame from its matrix, so keys, constraints, IK and expressions all count. Only channels that move, or hold away from the rest pose, are written, and only the keys a player could not interpolate: a hold or an even move is two keys (within 0.01 mm and 0.01 degrees). Interpolation is linear; Maya's tangents are followed by the samples, not written. |
| Names | A node, material or morph target that came from a glTF with a name Maya cannot hold (`Bone.001`, `mixamorig:Hips`, `Left Arm`, non-ASCII) is written under that name again, as long as it still has the Maya name the import gave it. `expected` and `bones --against FILE.glb` use the same names. |
| Missing textures | A texture file that is not on disk is left out and named in `issues`. |
| Constraints, IK handles, effectors | Not written as nodes. |

`--animation` writes one animation named after the file, `--clip NAME` one named after the clip, and `--clips` one animation per clip of the scene (Game Exporter rows that export, and bookmarks), ordered by first frame. Two clips with one name and different ranges stop the export: an engine finds animations by name.

The same checks run before writing, and the file is read back after: `written` and `issues` mean what they mean for FBX. `--preset` and `--copy-textures` do not apply.

`bmaya file import FILE.glb` goes through the same library, inside one undo step. The file's node transforms are kept (no drop to the floor, no freeze). Embedded images are written to the project's `sourceimages` folder; a texture file missing next to a `.gltf` is a warning in the Script Editor, not an error. A name Maya cannot hold is changed (`Bone.001` becomes `Bone_001`) and kept on the node in the `gltfName` attribute for the next export. Draco-compressed meshes come in with their skin once the decoder is installed. Animation with CUBICSPLINE interpolation keeps its tangents for translation, scale and morph weights; its rotation is keyed on every frame. Maya has one timeline: animations that do not overlap in time (a file exported from one timeline, like `--clips` writes) keep their frames; overlapping ones (most files: each starts at 0) are laid out one after another in file order, 10 frames apart, on whole frames. Each gets a time slider bookmark with its name, so `bmaya clip` lists it and `bmaya export --clip NAME` finds it; the result's `clips` lists them, and the animation range grows to hold them.

Files compressed with meshopt (`EXT_meshopt_compression`, `KHR_meshopt_compression`) are not read: `bmaya file import` and `bmaya inspect` stop and name the extension. Get the file without it: export it again, or run gltfpack on the source without `-c` or `-cc`. A file that only lists the extension as used, with the plain data in its fallback buffer, is read.
