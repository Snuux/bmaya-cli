---
name: bmaya
description: Drive Autodesk Maya from the shell with the `bmaya` command-line tool - inspect a scene, run maya.cmds Python, model, rig, animate, take viewport screenshots, audit meshes, export FBX for Unity, Unreal or Godot. Use whenever the user asks to do something in Maya, mentions Maya, Майя, mayapy, .ma or .mb scenes, maya.cmds, or wants a game asset built, checked or exported from Maya. Works with the Maya the user has open, and starts a Maya without a window when none is running. Not for Blender.
---

# bmaya: Maya from the command line

`bmaya` is on PATH. Each command talks to a running Maya, prints one line of JSON and exits. This is Maya, not Blender: `maya.cmds`, never `bpy`.

## First

```bash
bmaya guide
```

It is short: the working loop, how to send code, a table of which command does what, the rules. Then, before working in an area, read only its topic: `bmaya guide model`, `uv`, `wrap`, `skin`, `bones`, `anim`, `export`, `look` (poses and shots without changing the scene), `code` (the `bm` helpers), `sessions`, `blender`. `bmaya COMMAND --help` gives one command's flags with examples and names its topic.

## The loop

```bash
bmaya scene                     # what exists: unit, up axis, fps, nodes
bmaya exec -f step.py           # change it (or: bmaya exec <<'PY' ... PY)
bmaya views NAME -o views.png   # look at a model; open the PNG
bmaya undo                      # take your last step back
```

## Rules that hold everywhere

- Errors come on stderr as `error:` and `hint:`. Follow the hint.
- Exit code 3: Maya is starting or still runs a command you sent. Never resend it; `bmaya wait` prints its result.
- A Maya you started without a window is yours: at the end `bmaya file save PATH`, then `bmaya stop`. A Maya with a window is the user's.
- A scene of your own that nobody needs: do not save it, drop it with `bmaya stop --discard`, or `bmaya file new --discard` to go on with an empty one.
- Never pass `--force` unless the user asked. If `undo` reports `blocked_by`, stop and ask.
- A dedicated command beats a script: check `bmaya guide`'s table before writing checks, loop walkers, skin math or export code in `exec`.
