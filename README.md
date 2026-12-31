<p align="center">
  <img src="assets/banner.svg" alt="bmaya-cli: Autodesk Maya for AI agents, one command at a time. A terminal runs bmaya exec, shot and export; a barrel appears in the Maya viewport, then a picture and an FBX file" width="100%">
</p>

<p align="center">
  <img alt="Maya 2027" src="https://img.shields.io/badge/Maya-2027-37a5cc?style=flat-square">
  <img alt="Python 3.10+" src="https://img.shields.io/badge/python-3.10%2B-3776ab?style=flat-square&logo=python&logoColor=white">
  <img alt="MIT license" src="https://img.shields.io/badge/license-MIT-7fd1a8?style=flat-square">
</p>

`bmaya` is a command-line tool that lets an AI agent or a script work in Autodesk Maya: inspect the scene, run `maya.cmds`, look at a screenshot, audit meshes, export FBX. Anything with a shell can use it: Claude Code, Codex, Cursor, CI.

- Each command prints one line of JSON and exits. No server to run, no dependencies.
- Little sits in the agent's context: a short `bmaya guide`, then one topic (modeling, skin, animation, export...) only when the work needs it.
- Works in the Maya you have open, or starts one without a window when none is running.
- Several agents can share one Maya: each undoes only its own steps.
- Errors say what to try next, and every command is journaled before it runs, so a crash leaves a trace.

<p align="center">
  <img src="assets/how-it-works.svg" alt="An agent or script runs bmaya in a shell; each bmaya process talks to a bridge inside Maya over a local socket" width="100%">
</p>

## Install

You need Autodesk Maya (tested on 2027) and [uv](https://docs.astral.sh/uv/). Only Windows is tested.

```bash
git clone https://github.com/Snuux/bmaya-cli.git
uv tool install ./bmaya-cli
```

That is enough for a Maya without a window. To also use a Maya you open yourself, copy the bridge into it and restart Maya. The same command installs scipy for `bmaya wrap`, `bmaya skin --bind`, `--fix`, `--fold` and `--shape` (Maya 2027; the first time it downloads about 35 MB):

```bash
bmaya install
```

Tell your AI agents about it:

```bash
bmaya install --agents
```

This puts two short [skills](https://agentskills.io), one on the commands and one on the order of work, where Claude Code, Codex, Cursor, Gemini CLI, Copilot, OpenCode and [others](docs/agent-skill.md) look for them, so an agent reaches for `bmaya` when you mention Maya.

For `.glb` and `.gltf` export and import, also run `bmaya install --gltf`. It adds the optional [maya-glb-io](docs/export.md#gltf) library; everything else works without it. `bmaya install --draco` also adds the decoder for Draco-compressed files.

`bmaya doctor` checks the result. To update: `git pull`, `uv tool install --reinstall ./bmaya-cli`, `bmaya install`, restart Maya. That `bmaya install` also updates the skills of your agents.

## Quick start

No Maya needs to be open. The first command starts one without a window, which takes 10 to 20 seconds.

```bash
bmaya scene
bmaya exec "result = cmds.polyCube(name='crate')"
bmaya shot -o shot.png
bmaya undo
```

Each prints one line (the first is shortened here):

```json
{"file":"untitled","unit":"cm","up":"y","fps":24,"nodes":[],"shown":0,"total":0}
{"stdout":"","result":["crate","polyCube1"],"truncated":false}
{"path":"C:/work/shot.png","width":800,"height":450,"view":"ACES 1.0 SDR-video (sRGB)","frames":[1],"offscreen":true}
{"undone":1}
```

A Maya without a window runs until you stop it:

```bash
bmaya file save crate.ma
bmaya stop
```

## Tell your agent

An agent does not know the tool exists until told. Paste this into your project's `CLAUDE.md` or `AGENTS.md`:

```markdown
## Maya

Autodesk Maya is driven with the `bmaya` command in the shell.
Run `bmaya guide` once before the first use: a short manual, with `bmaya guide TOPIC` for modeling, skinning, animation, export and the rest. `bmaya --help` lists the commands by group.
Every command prints one line of JSON on stdout. Errors go to stderr as `error:` and `hint:` lines; follow the hint.
Exit code 3 means Maya is still starting, or still runs a command after `--wait` seconds (default 100): do not send the command again, `bmaya wait` prints its result.
Pass multi-line code through stdin (`bmaya exec <<'PY' ... PY`) or `bmaya exec -f FILE`, not as an argument.
Look at your work with `bmaya shot -o shot.png`, or `bmaya views NAME -o views.png` for a model, and open that file.
If a `note:` line says a Maya was started for you, save with `bmaya file save PATH` and run `bmaya stop` when the work is done.
```

## What it can do

| | Commands | Read more |
|---|---|---|
| Look | `scene` `object` `shot` `views` `playblast` | [Modeling](docs/modeling.md), [Animation](docs/animation.md) |
| Change | `exec` `batch` `undo` `file` `file status` `wait` | [Scene changes](docs/scene.md) |
| Model | `audit` `diff` `remesh` `reduce` `cleanup` `lod` `ao` `mirror` `wrap` | [Modeling](docs/modeling.md) |
| UVs and edge flow | `uv` `topo` | [UVs and textures](docs/uv.md), [Topology](docs/topology.md) |
| Skin and skeleton | `skin` `bones` `rig` `transfer` | [Skin weights](docs/skin.md), [Skeletons and mirroring](docs/skeleton.md) |
| Animate | `anim` `clip` `motion` | [Animation](docs/animation.md) |
| Export | `export` `inspect` | [Export](docs/export.md): FBX presets for Unity, Unreal and Godot, glTF, the Game Exporter, meshes as JSON for Python |
| Run Maya | `status` `sessions` `use` `start` `stop` `doctor` `logs` | [Sessions](docs/sessions.md), [Troubleshooting](docs/troubleshooting.md) |

Pictures are PNG files an agent opens and reads: viewport shots and contact sheets, a model from several sides, skin weights, UV layouts, edge loops, animation curves, a sheet that measures a walk or a punch. Checks answer with numbers and a list of `issues`. Exports are read back from disk and compared with the scene.

<p align="center">
  <img src="assets/views.png" alt="A low-poly character drawn from the front, the right and three-quarter view, colored by the joint that moves each vertex, with edges on top and its width and height in centimetres" width="100%">
</p>

That sheet is `bmaya views --style influence --views front,right,persp -o views.png`, drawn in a Maya without a window: a color per joint of the skin. The character is from Kenney's [Animated Characters](https://kenney.nl/assets) (CC0).

[All commands with their options](docs/commands.md) are on one page, with the exit codes. `bmaya COMMAND --help` explains each one with examples, and `bmaya guide` prints the manual for agents, one topic at a time.

## Security

The bridge listens on `127.0.0.1` only, on a random port, and every request carries a per-session token kept in `~/.bmaya/sessions/`. This is not a sandbox: `bmaya exec` runs arbitrary Python in Maya with your user rights, and any local process that can read your home folder can read the token.

## Uninstall

```bash
bmaya uninstall --agents
bmaya uninstall        # the module and scipy
uv tool uninstall bmaya-cli
```

Delete `~/.bmaya/` if you don't need the logs.

## Development

```bash
uv sync
uv run pytest
uv run ruff check
"C:\Program Files\Autodesk\Maya2027\bin\mayapy.exe" tests/maya/check_handlers.py
```

The tests don't need Maya. The last command checks the Maya-side handlers in Maya's own Python.

## License

MIT, see [LICENSE](LICENSE).
