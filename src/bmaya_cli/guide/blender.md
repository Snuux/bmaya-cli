# Blender to Maya

| Blender | Maya |
|---|---|
| `bpy.data.objects` | `cmds.ls(type="transform", long=True)`, `cmds.ls(selection=True)` |
| `bpy.ops.mesh.primitive_cube_add` | `cmds.polyCube(name="crate")` returns `[transform, historyNode]` |
| Object holds mesh data | Transform node plus a shape child (`crate`, `crateShape`). Move/rotate the transform. |
| Collections | Groups (`cmds.group`) for hierarchy, sets (`cmds.sets`) for membership |
| Modifiers | Construction history (`polyBevel1`, ...) and deformers; `cmds.delete(obj, constructionHistory=True)` bakes |
| Z up, meters, radians | Y up, centimeters, degrees (check `bmaya scene`: `up`, `unit`) |
| `obj.keyframe_insert` | `cmds.setKeyframe(obj, attribute="translateY", time=12, value=50)` |
| Armature, bones, vertex groups | Joints (`cmds.joint`) plus `skinCluster` |
| Parent with automatic weights | `bmaya skin MESH --bind ROOT` |
| Materials, slots | Shader node plus `shadingEngine` set; assign the object to the engine |
| `obj.name` unique | Short names may clash. Use long paths like `|props|crate` |

Components: `crate.f[1]`, `crate.e[0:3]`, `crate.vtx[0]`. Flatten ranges with `cmds.ls(sel, flatten=True)`. Most `cmds` calls return lists, not strings.
