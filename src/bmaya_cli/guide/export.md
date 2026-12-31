# Export and model files

Before export: freeze transforms and delete history on game assets, `bmaya cleanup NAME` if `bmaya audit` lists geometry issues, then `bmaya audit` again. Without `--selection` the whole scene is exported.

A mesh to read or change in Python outside Maya goes out as data, `bmaya export FILE.json MESH`, and back with `bmaya file import` (`bmaya guide code`).

Which way to export: with Game Exporter nodes in the scene (`bmaya clip` shows `exporters`), `--game-exporter`; otherwise `bmaya export FILE` with `--clip NAME` per clip, or one glTF with `--clips`.

## FBX

- `bmaya export FILE.fbx --preset unity|unreal|godot` instead of `cmds.file(type="FBX export")` or `FBXExport`. An FBX keeps the model's size: Maya writes a metre scene in centimetres, so a 1 m crate reads 100 wide in `bmaya inspect` (`unit: cm`), and `options.units` in the result is the scene's unit. `--preset unreal` triangulates and writes smoothing groups. Name the nodes right after FILE (`bmaya export out/bush.fbx bush_a bush_b`) instead of selecting them; `--with bush_a.t=0,0,0` holds a value only while the file is written, so a prop goes out at the origin and stays where it is in the scene. Add `--selection`, `--animation`, `--start N --end N` (frame 0 works), or `--clip NAME` to bake one clip into a take of that name.
- It refuses a mesh with no faces or one that would come out inside out, then reads the written file back: check `issues` in the result before telling the user the export worked.
- `issues` also names what the file cannot carry: blend shape weights that Maya nodes drive (correctives, a driven key, a network) and, without `--animation`, joints that constraints, driven keys or node networks set. The engine needs its own drivers for those.
- `bmaya export --game-exporter [NODE]` when the scene has Game Exporter nodes (File > Game Exporter): it exports as their Export button does, a file per clip with one take each, and checks every file. `--clip NAME` for one clip, `--copy-textures` to put a model's textures next to its FBX. Use it instead of scripting the Game Exporter.

## glTF

- `bmaya export FILE.glb` (or `.gltf`) writes glTF through maya-glb-io, an optional library: `bmaya doctor` says whether it is installed, `bmaya install --gltf` installs it. The file is Y-up and in metres whatever the scene unit; textures are embedded in `.glb` and copied next to `.gltf`. Every node that moves is sampled each frame, keys, constraints and IK alike; keys that linear interpolation reproduces are then left out, so a hold is two keys.
- The file holds the scene as it is: materials on faces, hard and soft edges, locked normals, the current colour set (`COLOR_0`), every shape of a transform, instances as one shared mesh. A material colour is written as it looks in Maya, converted from the scene's rendering space, so `bm.material(name, "#c82828")` is `#c82828` in the engine; an FBX holds the stored value.
- `--clips` writes every clip of the scene as its own named animation in one file, which engines and web viewers want; `--clip NAME` and `--animation` work as for FBX. `--preset` does not apply. The file is read back and checked like an FBX.
- Normal maps go into a glTF as they are (`options.normal_maps: opengl`, the glTF rule), whatever Maya's glTF option window has saved. Flip the green channel of a DirectX map first.
- A Z-up scene is reported in `issues`: the file is not turned. A texture file not on disk is left out and named in `issues`. A node imported from a glTF under a changed name is written under its glTF name again.
- `bmaya file import FILE.fbx` (or `.ma`, `.mb`, `.obj`) adds a file to the scene instead of `cmds.file(i=True)` in `exec`; it loads the FBX plug-in itself and lists the new top nodes in `imported`. Maya cannot undo it and forgets the steps before it: to go back, delete these nodes. `--namespace src` puts everything it brings under `src:` (`src1:` when `src` exists: use `namespace` from the result), so a downloaded model or a second copy of a character does not clash with or merge into the scene's nodes. An FBX from another tool may come in centimetres with a scale of 100 on its root: `bmaya object ROOT` shows it.
- `bmaya file import FILE.glb` brings a glTF in: meshes, materials, skin, morph targets, animation. Each animation becomes a clip (a bookmark) listed in `clips`; animations that overlap in time are laid out one after another. `bmaya undo` takes it back. Embedded textures go to the project's `sourceimages`. Names Maya cannot hold are changed (`mixamorig:Hips` becomes `mixamorig_Hips`): use the Maya names in commands. A Draco file needs the decoder: `bmaya install --draco` adds it (it runs pip, so ask the user first). A file compressed with meshopt is not read, by `file import` or `inspect`: get it without the compression.

## Reading a file without Maya

`bmaya inspect FILE.fbx` (or `.glb`, `.gltf`) reads a model file without Maya: unit, up axis, fps, meshes and their counts, skin, the skeleton with bind positions (`--axes` adds each joint's axes), takes with frame ranges, textures and whether they are found. Use it to check what an export wrote, or to read a file from the game, instead of importing it or opening Blender. A glTF stores no frame rate: with `fps_from: keys` the rate is a guess from key spacing, trust `seconds`.

`bmaya bones ROOT --against FILE` and `bmaya uv NAME --against FILE` compare a skeleton or a UV layout with a file.
