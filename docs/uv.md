# UVs and textures

`bmaya uv` reads a mesh's UV layout in numbers, makes a new one, packs the shells of one or several meshes into one square, says whether a texture was painted for it, draws the layout over the textures, compares two layouts, and bakes the surface's position and normal into UV space. Agents used to dump UVs through OpenMaya and draw them with PIL to catch a texture painted for an older layout, hash UVs by hand to check that a layout did not change, and run Blender to bake positions into the layout.

## The report

`bmaya uv NAME [--set S] [--size N]` reports one mesh and its current UV set (or `--set`), up to 250000 faces (about 70 microseconds a face; a denser mesh would not answer in time).

| Key | Means |
|---|---|
| `sets`, `set` | The UV sets, which is current, and the one read. |
| `uvs`, `faces`, `range` | Counts, and the u and v range. `faces_without_uvs` when some faces have none. |
| `size` | The texture size the texel numbers use: `--size`, else the largest texture of the mesh, else 1024. |
| `shells` | Each shell (faces joined through shared UVs) with its `id`, `faces`, `uv_area` (share of the 0-1 square), `area` (on the surface as the mesh stands in the scene, its scale included, in scene units squared), `density` (texels per scene unit at `size`) and `box`, largest first. The `id` stays the same when UVs move, as long as the shells keep their faces. |
| `coverage` | Share of the 0-1 square the layout covers. |
| `overlap` | Share of the square used more than once: shells on top of each other, or a shell folding over itself. A texel under ten stacked shells counts once. Every UV tile is counted, so tiles side by side (UDIM) do not overlap and the share can pass 1. Always measured at 1024 texels, whatever `--size` says; `bmaya audit` reports the same number. The picture shows the 0-1 square only. |
| `flipped` | Faces mirrored in UV (their UVs wind the other way). Mirrored halves of a symmetric model are often meant to be. |
| `density` | The lowest and highest shell density, and the unit. |
| `stretch` | How evenly faces get texture: each face's texel density against the mesh's average, as a length ratio. `low` and `high` are the 5th and 95th percentile; `off` lists faces over 2 or under 0.5, the worst first. |
| `padding` | The narrowest gap between two shells and between a shell and the edge of the square, in texels at `size`. `null` means wider than `checked_up_to` (16, or twice the padding a pack was asked for). |
| `hash` | Eight hex digits of the UVs corner by corner, rounded to 4 digits: the same layout gives the same hash. |
| `textures` | The file textures of the materials on this mesh (this instance of it): `node`, `path`, `slot` (`color`, `normal`, or the attribute they feed, also through a layered texture or a color correction), `size`, `color_space`, `found`, and `tiles` for a UDIM or other tiled path. |

Issues: faces without UVs, overlapping shells (fine when intended: mirrored or stacked islands, atlas cards), shells less than 2 texels apart (mipmaps bleed), a normal map not read as Raw, textures not found, and textures that do not fit.

## Making a layout

`bmaya uv NAME --unwrap [--seams SPEC] [--set S] [--size N] [-o layout.png]` cuts the mesh along seams, unfolds the pieces with Maya's Unfold3D and packs them into the 0-1 square. The islands are packed as `--pack` does it (below; `--padding` and `--upright` work here too) and lie face up. When little of the square is covered, `note` says what holds the scale back. The reply is the report above and `unwrapped`:

| Key | Means |
|---|---|
| `seams` | Where the seams came from: `given`, `hard` or `auto`. |
| `edges` | How many edges that is. |
| `added` | Edges cut on top of them. |
| `islands`, `seconds` | The pieces of the layout, and the time it took to make. |

`--seams` takes:
- `e:12,15,20-31`: edge numbers, both ends of a range included;
- `FILE.json`: a list of edge numbers `[12, 15]` or of vertex pairs `[[0, 1], [1, 5]]`. Edges the mesh does not have are an error that names the first few;
- `hard`: the mesh's hard edges, where the shading really breaks (locked normals mark every edge of an imported mesh hard);
- `auto`: the seams Unfold3D finds; a ring is opened along its two shortest ways around.

Without `--seams` it takes the hard edges when they give a clean layout: no island folded or badly stretched, and not a heap of crumbs. Otherwise `auto`.

A piece lies flat without tearing only when it is a disc. A closed piece, a tube with two open ends or a handle gets the shortest cuts that make it one, whoever chose the seams. In an `auto` layout islands that come out folded or stretched more than about 1.5 times are also cut in two. Your own seams and `hard` are not added to for that: `issues` names a face in each island that lies on itself, faces that came out mirrored, and seam edges that open nothing because they reach no border or other seam.

Only the UV set changes. A skinned or deformed mesh is unfolded from its rest shape, and the layout is written there, under the deformers, so shape, normals, weights and blend shape targets stay as they are and no nodes pile up. UV edits made by hand above the deformers in the same set are replaced. A mesh with modeling history keeps it and gets the layout as nodes on top of it. `--set` makes the set when it is missing and leaves the current one current. Instances of the mesh share the layout. One `bmaya undo` brings the old UVs back. A mesh of 50000 faces takes about 25 s.

It refuses a mesh from a referenced file (the layout would be lost on save: unwrap it in its own file), faces with holes in them, a mesh made of double faces that share their edges (`bmaya cleanup` takes them apart), and a mesh whose faces were edited after it was skinned.

## Packing

`bmaya uv NAME [NAME ...] --pack [--set S] [--size N] [--padding PX] [--scale WHAT=N ...] [--upright] [-o layout.png]` takes the shells that are there and lays them into the 0-1 square: after moving seams or UVs by hand, or to put several meshes on one texture. A group stands for the meshes under it.

- Every shell gets the same texel density. It is measured on the rest shape at the size the mesh has in the scene: a mesh scaled twice as large gets twice the texels along its sides.
- A shell is turned so that its long straight edges run along U or V, and after that only by quarter turns. A shell without such edges takes the turn with the smallest box. Mirrored shells stay mirrored.
- `--padding PX` is the least gap between shells and to the edge of the square, in texels at `--size`. Without it: 4, on a texture over 1024 the same share of it (16 at 4096), and on one under 128 a thirty-second of its side.
- `--scale WHAT=N` gives a part N times the length (N × N the area), and can be repeated: `head=1.5` a mesh or a group, `3=2` the shell with that `id` in the report, `head:3=2` a shell of one of several meshes. A shell named twice gets both factors.
- `--upright` points the scene's up to the top of the texture in every shell that has an upper end. A shell that wraps several sides follows most of them. Shells seen from above or below keep the straight turn. It costs some coverage, because these shells are not turned.

For one mesh the reply is the report above and `packed`; for several, `packed`, `overlap`, `issues` and `meshes`: the `set`, `shells`, `density` and `hash` of each. `packed` has:

| Key | Means |
|---|---|
| `meshes`, `islands` | How many were packed. |
| `density` | Texels per scene unit at `size`, before any `--scale`. |
| `coverage` | Share of the square the shells cover. |
| `padding` | The narrowest gap, measured on the result. |
| `size`, `seconds` | The texture size the texels are counted in, and the time it took. |

`issues` also says when shells lay on each other before and have places of their own now (mirrored or stacked halves are often meant to share), when shells have no area in UV, and what holds the scale back when little of the square is covered: a shell as long as the whole square, or the padding.

Only the UV set changes, as with `--unwrap`. It refuses a mesh from a referenced file, faces with holes in them, a mesh whose faces were edited after it was skinned, and a mesh without UVs or with most of its shells squeezed to points and lines, as for a palette texture (unwrap that one first). All meshes are written or none: when one cannot take its layout, or the shells do not fit, every old layout stays. One `bmaya undo` takes the whole pack back. Instances count once. With `-o` several meshes are drawn in one square, a color per mesh.

The packer is bmaya's own: Maya's `u3dLayout` does not hold the padding it is given (2.8 texels of 4 on some models). 200 shells take about 2 to 5 s.

## Does a texture fit the layout?

`fit` checks the color textures of the mesh's materials and every `--texture PNG`, four at most (about a second each): `fit` lists `shown` of `total`, and an issue names the ones left out. A painted texture changes sharply along the outlines of its UV shells: seams, the padding color, the end of the painted area. So the strongest edges of a texture crowd near the outlines of the layout it was painted for, and are spread at random over any other layout.

`lift` measures that: the share of the texture's strongest edges (the top 3% after a light blur, at 1024 px) that lie within 2 texels of a shell outline, divided by the outlines' share of the image. 2.5 and up `fits`, 1.5 and below `does not fit`, between is `unclear`. The lift cannot pass 1 over the outlines' share, so where the outlines cover a large part of the image (many small shells, thin strips) both marks come down toward that limit, and past half the image every texture is `unclear`. A texture with almost no sharp edges is `unclear` whatever the layout. Tiled textures (UDIM) are not checked. It is a heuristic, made for the case below; trust the picture over the number when they disagree.

On the Zombie hand's history the three textures and three layouts from git give: textures on their own layout 4.1, 5.5 and 12.0; on another layout 0.56 to 1.34. The texture painted for the layout of commit 406b806 reads `does not fit` (0.56) on the current layout: that is the stale texture the agents caught by eye.

Each texture takes about 1 s; four textures and the picture about 10 s.

## The picture

`bmaya uv NAME -o layout.png` draws the layout over each texture (up to four, side by side): shells tinted in turn with a darker line where a shell ends, overlapping faces red, mirrored faces with a purple outline, the 0-1 square dashed, and each tile labelled with the texture and its fit. Without textures it draws the bare layout.

## Comparing layouts

`--against MESH` compares with another mesh in the scene, `--against FILE.fbx|.glb|.gltf` with a mesh in a model file (the one with the same name, or the only one), read by the command line. Both sides use the `--set` UV set when they have it (an FBX names its sets; glTF reads `TEXCOORD_0`), and `sets` says which each used. `against` gives the face and UV counts and UV areas of both, both hashes, and when the faces match corner by corner, how many corners moved and how far; `same` is true when none did. When the faces are split another way (glTF has only triangles, and `export --preset unreal` triangulates) `same` is null and `unmatched_uvs` counts the UVs of each side with no UV of the other within 0.0001: `[0, 0]` is the same layout cut into triangles.

## diff

`bmaya diff NAME` after `--mark` also compares the current UV set corner by corner: `uv_changed`, and `uv` with how many corners `moved` and the `max_move` (or the `set` if it changed). An edit that only moved UVs shows `moved: 0` with `uv_changed: true`.

## Baking position and normal

`bmaya uv NAME --bake position,normal [--size 2048] [--pose bind|current] -o FOLDER` writes (2048 is also the largest size: a bigger bake would not answer in time):
- `NAME_position.npy`: float32, size × size × 3, each texel's point on the surface in the mesh's object space, in the scene unit;
- `NAME_normal.npy`: the same with the surface normal, blended from the vertex normals (hard edges stay hard);
- `NAME_mask.png`: white where a face covers the texel.

Row 0 is the top of the texture (v = 1), as in the PNG; `numpy.load` reads the files. A skinned mesh is baked at its bind pose (the mesh the skin starts from), like Blender's rest pose, unless `--pose current`; when faces were added or deleted after the skin, the bind pose no longer lines up and only `--pose current` bakes. Texels outside every face are 0. There is no padding: grow the maps yourself if a filter needs it.

The baker is bmaya's own rasterizer, not Maya's: `convertSolidTx` cannot write float positions in a Maya without a window (EXR fails, TIF is 8-bit and clamped). 2048 × 2048 takes about 4 s per map on the Zombie hand; its coverage, 0.5211, is the layout's UV area.
