# UVs and textures

- `bmaya uv NAME --unwrap -o layout.png` makes a new layout: cut, unfolded, packed, checked. `--seams` says where to cut: `e:12,20-31`, `hard` edges, `auto`, or FILE.json; without it bmaya picks. `--set lightmap` makes a second set. It works on a skinned, posed mesh; `bmaya undo` takes it back.
- `bmaya uv NAME [NAME ...] --pack -o layout.png` lays the shells that are there into one square, at one density: after editing UVs or seams by hand, or to put several meshes on one texture. `--padding 8` texels at `--size`; `--scale head=1.5`, `3=2` or `head:3=2` gives a mesh or a shell more length; `--upright` keeps the model's top on top (for painting, wood, bricks). `--padding` and `--upright` also go with `--unwrap`. Shells that lay on each other on purpose get places of their own: `issues` says so.
- `bmaya uv NAME` checks the layout: shells with texel density, coverage, overlaps, mirrored faces, stretch, padding between shells in texels, a `hash` of the layout, and the mesh's textures. Run it after any UV change. `overlap` is the share of the texture used twice, the same number `bmaya audit` gives; intended overlap (mirrored or stacked islands, atlas cards) is fine.
- `fit` says whether each color texture (and any `--texture PNG`) was painted for this layout: `does not fit` means a texture painted for an older layout. Check it before saying a texture is right.
- `-o layout.png` draws the layout over the textures: look at it after any UV change and before painting.
- `bmaya views NAME --style checker -o checker.png` shows the layout on the model: look at it after unwrapping. Cells should be square and alike (`checker` has their size on the model); a backwards F is a mirrored island, red lines are seams, grey faces have no UVs.
- `--against FILE.fbx` (or another mesh) compares layouts; `same: null` with `unmatched_uvs: [0, 0]` is the same layout cut into triangles. `bmaya diff NAME` after `--mark` says `uv_changed`.
- `--bake position,normal -o maps` writes float .npy maps of each texel's position and normal (bind pose for a skinned mesh, 2048 at most), for procedural texturing, instead of baking in Blender.

## Recipes

```python
# copy UVs from another mesh of the same shape
cmds.transferAttributes("high", "low", transferUVs=2, transferNormals=1, sampleSpace=0)
cmds.delete("low", constructionHistory=True)
```

```python
# UV sets
cmds.polyUVSet("crate", currentUVSet=True, uvSet="map1")
result = cmds.polyUVSet("crate", query=True, allUVSets=True)
```
