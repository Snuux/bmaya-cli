# Sessions, sharing and start/stop

How `bmaya` picks a Maya, how several agents share one, and how a Maya without a window is started and stopped.

## Several Mayas

<p align="center">
  <img src="../assets/sessions.svg" alt="Three agents running bmaya commands: one with its own Maya, two sharing a Maya, and a Maya without a window started with bmaya start" width="100%">
</p>

Each Maya registers in `~/.bmaya/sessions/<pid>.json`; the session id is the Maya process id. With one Maya running, commands use it. With several, a command fails and lists them until you pick one:

```bash
bmaya sessions
```

```json
{"sessions":[{"id":"4120","scene":"C:/work/hero_rig.ma","maya_version":"2027","busy":false,"clients":1,"current":false,"headless":false},{"id":"7788","scene":"C:/work/props_kit.ma","maya_version":"2027","busy":false,"clients":2,"current":false,"headless":false}],"current":null,"client":"claude-48d81738"}
```

```bash
bmaya use 7788
```

`bmaya status` prints the same list and adds, under `scene`, what `bmaya file status` says for the Maya your commands talk to: what changed since the last save. It never starts a Maya.

Each command is a new process, so the choice is kept on disk, in `~/.bmaya/clients/<label>.json`, one file per client. Another agent has another label and can pick another Maya. `--session ID` overrides the choice for a single command.

If the Maya you were using is gone, the next command fails once and says so: the session "was stopped or closed", "was ended by client ..." with `bmaya stop --kill`, or it "exited or crashed", with the path of its journal. The message also names the scene that was open last and the `bmaya file open PATH` that opens it as last saved, or says that it was never saved. It is not silently replaced. The command after that uses another running Maya or starts a new empty one.

Every command that talks to Maya pings each registered session and deletes the entries whose Maya is dead. A Maya that doesn't answer within 3 seconds is kept and shown as `busy`.

### Who is calling

The bridge needs to know which commands come from the same agent. The client label is taken from, in this order:

1. `--client LABEL` or the environment variable `BMAYA_CLIENT`.
2. The agent's session id in the environment. Claude Code sets `CLAUDE_CODE_SESSION_ID`, which gives a label like `claude-48d81738`.
3. The nearest ancestor process that is not a shell, as `name-pid`: the agent or the terminal.

So all commands of one agent share a label, and two agents get different ones. `bmaya sessions` shows yours as `client`.

Each command also carries a short hash of the agent's session id, when there is one. With it `stop`, `file new` and `file open` know an agent that took a second label: its other label is not another client. Undo still goes by the label, so subagents with labels of their own don't undo each other's steps.

### Sharing one Maya

Several agents can pick the same Maya. Commands still run one at a time, and the bridge keeps the agents out of each other's way:

- `bmaya sessions` shows `clients`: how many callers ran a command in that Maya during the last 10 minutes. Pings and `bmaya sessions` itself don't count.
- `bmaya undo` reverts only the caller's own steps. Maya has one undo queue, so an agent can undo only while its own step is on top. If the latest change came from another client or from you in the Maya window, undo stops there and names it in `blocked_by` (a client label or `maya-ui`); with nothing undone it is an error. Selection changes and the callbacks Maya runs by itself, such as after an FBX import, don't count: undo steps over them. With `--force` the agent also undoes your UI changes that sit on top of its step. Another client's steps are never undone. In a Maya without a window `maya-ui` stands for a change no bmaya command made, such as one from a callback or a script.
- `bmaya file new`, `bmaya file open` and `bmaya stop` are refused when another client ran a command in that Maya during the last 10 minutes, or when the scene has unsaved changes. `--discard` drops the unsaved changes of a scene only the caller worked in ([below](#dropping-your-own-unsaved-scene)); `--force` overrides every refusal, and an agent passes it only on your word. In a Maya without a window, where nobody edits in the UI, a scene that is only flagged modified is let through when `bmaya file status` would say `same: true`, with a `note` in the result; in a Maya with a window the flag alone still refuses, because `file status` does not compare every kind of edit (blend shape weights, constraints, render settings). `save` and `import` are not restricted.

### Dropping your own unsaved scene

`--discard` on `bmaya stop`, `bmaya file new` and `bmaya file open` drops the unsaved changes of a scene that only the caller worked in. It is the safe part of `--force`, so an agent may use it without asking. It is refused:

- in a Maya with a window: that scene is yours. Only `bmaya stop` takes it there, in the Maya the same agent started ([below](#a-maya-with-a-window));
- when another client ran any command in that Maya, a read included, since the scene was opened, made new or saved;
- like the command without it, when another client ran a command there during the last 10 minutes.

The result says what went, in `discarded`: the `scene` (its path or `untitled`), how many nodes were `added`, `deleted`, `renamed` and `changed` as [`bmaya file status`](scene.md) counts them, up to 10 of their `names`, and changed scene `settings`. With no snapshot to compare with it says `"compared": false` instead of counts. The file on disk is not touched. With nothing unsaved the option changes nothing and there is no `discarded`.

```bash
bmaya file new --discard
```

## Starting and stopping Maya

When a command needs Maya and none is running, it starts one and uses it: `mayapy` with the bridge, no window, no module install needed. The command waits up to 40 seconds. If Maya needs longer, it exits with code 3 and asks you to run it again in about 15 seconds. Two commands that start at the same moment share one Maya. `sessions`, `use` and `stop` never start Maya.

To start one explicitly:

```bash
bmaya start
```

It waits up to 120 seconds (about 18 on one Windows machine), prints the new session and makes it your current one. `--scene FILE` opens a scene. `--gui` starts Maya with its window, which needs `bmaya install`.

Every `bmaya start` starts a Maya of its own, also when two run at the same moment: each gets the Maya with its scene. So if it exits with code 3, don't run it again: `bmaya sessions` shows that Maya once it is up, and `bmaya use ID` makes it yours.

There are no timers. A Maya without a window runs until you stop it:

```bash
bmaya stop
```

`stop` takes a session id if you don't mean your current Maya. Nothing asks about unsaved changes: `stop` refuses instead, so save with `bmaya file save` first or pass `--discard`. The refusal names what is unsaved. The result names the scene and says with `modified` whether unsaved changes were dropped.

### A Maya with a window

A Maya you opened is never closed by `bmaya stop`, with any option. Only an agent that started one with `bmaya start --gui` can close it, and only while it is still the agent's:

- `bmaya start --gui` tells the new Maya who started it. The bridge believes that only when its own parent process is that very command, so a Maya opened from another Maya, or from a shell that has the same environment, counts as yours. A Maya that `BMAYA_AUTOSTART=gui` started counts as yours too.
- Once you worked in its window, it is yours: a change, an undo or a selection made by hand, or a scene you opened, made new or saved there. Looking around with the camera leaves no trace and doesn't count.
- Unsaved changes hold it, unless `--discard`. In a Maya with a window the modified flag alone is enough, since not every kind of change is compared.
- While a dialog is open, `stop` is refused and names the dialog.

It then quits without asking anything, which took 4 to 15 seconds here; `bmaya stop` waits up to 60 for the process to be gone.

### A command that hangs

`stop` waits for the command Maya is running. When that command hangs, end the process instead:

```bash
bmaya stop --kill
```

```json
{"stopped":"4120","scene":"C:/work/crate.ma","exited":true,"killed":true,"interrupted":"execute_maya_code"}
```

Unsaved work is lost. `--kill` never ends a Maya that has a window, with `--force` or without. It is refused when another client ran a command there in the last 10 minutes, or still runs one, and when no command is running, because `bmaya stop` is enough then and guards unsaved changes; `--force` overrides both. The journal gets a `killed` record with the client that did it, and `bmaya logs --crashes` does not list the session.

| Variable | Meaning |
|---|---|
| `BMAYA_AUTOSTART` | What the first command starts when no Maya is running: `headless` (default, no window), `gui` (the normal Maya window, needs `bmaya install`) or `off`. |
| `BMAYA_MAYA` | Maya install folder or its `mayapy`. Default: the newest Maya in the standard install location. |
| `BMAYA_HOME` | State folder. Default: `~/.bmaya`. |
| `BMAYA_CLIENT` | Client label, see [Who is calling](#who-is-calling). |

### Screenshots without a window

A Maya without a window has no viewport, so `bmaya shot` renders through Maya's hardware renderer, in the shape of the render resolution (or `--aspect`), from `persp` or the camera you name with `--camera`. The result has `offscreen: true`. Frame the subject with `--fit NAME`, or shoot from a place with `--camera "at=X,Y,Z to=X,Y,Z"`. The default `openPBRSurface` material is drawn as a plain lambert of the same base color. For the shot, `bmaya` turns on 4x anti-aliasing and Depth Peeling transparency, so the crossing cards of one mesh blend in depth order (a `--with hardwareRenderingGlobals.multiSampleEnable=off` or `--with hardwareRenderingGlobals.transparencyAlgorithm=1` item wins), turns on the renderer's color transform, so colors match the viewport, and turns off Maya's texture downscaling, which draws textures above 2048 as flat grey there. Both are put back afterwards; files on disk are not touched. Commands that need Maya's UI (`modelPanel`, `getPanel`, `playblast` from your own code) do not work there.
